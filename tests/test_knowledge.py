"""知識庫驗收 — 切塊、入庫、檢索、移除,以及「語料只有人挑過的報告」。

向量模型用假的:這裡驗的是流程與索引的一致性,不是檢索品質。
真模型的品質靠 VERIFY 那條路驗(輸入換句話說的查詢看撈不撈得到)。
"""
import numpy as np
import pytest

from knowledge import chunk as chunking
from knowledge.index import Index
from knowledge.store import Store

REPORT = """# L008 退貨率偏高的成因

## 這題要回答什麼
使用者想知道 L008 的客戶退貨率偏高,是哪一個 Sensor 量測參數造成的。

## 怎麼查的
先用 load_dataset 載入全廠,再以 L008 為壞組、L001 與 L003 為兩個對照組,
分別呼叫 compare_groups,避免把多組合併成一組而稀釋訊號。
接著把同站的六個通道各自用 evaluate_threshold 掃過一輪。

## 看到什麼
sensor_K3 在兩個對照組的比較裡方向一致,攔截率 3.1% 最貼近該產線退貨率 3.4%。

## 為什麼這樣判斷
排名只決定候選池;站內代表要看攔截率與退貨率的貼近程度,不是看排名。

## 結論
候選是 sensor_K3,門檻 12.5。要不要收門檻由產線決定。
"""

OTHER = """# 全廠良率的時序特徵

## 怎麼查的
用 time_profile 依生產順序切十段,看最長連續上升段數與首末段變化量。

## 看到什麼
L012 最長連續上升 9 段,首末段差 18%,是單調劣化不是散開。

## 結論
對應的處置是換件,不是收門檻。
"""


class FakeEmbedder:
    """字元計數當向量。夠驗流程,不代表語意品質。"""

    VOCAB = "退貨率門檻時序產線攔截站點比對abcdefghijklmnopqrstuvwxyz"

    def encode(self, texts: list[str]) -> np.ndarray:
        rows = [[float(t.lower().count(ch)) for ch in self.VOCAB] for t in texts]
        arr = np.array(rows, dtype="float32")
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return arr / norms


@pytest.fixture
def kb(tmp_path):
    store = Store(tmp_path)
    return store, Index(store=store, embedder=FakeEmbedder(), base_dir=tmp_path)


# ── 切塊 ──────────────────────────────────────────────────────────

def test_小段都在模型讀得完的長度內而且帶著所屬標題():
    """向量模型只讀得到前 150~200 字。每一小段都要整段被讀到,不然後面的內容不影響比對。"""
    pieces = chunking.split(REPORT)
    assert len(pieces) >= 5
    assert all(p.heading for p in pieces)
    assert all(len(p.text) <= chunking.PIECE_CHARS for p in pieces)
    assert all(p.for_matching.startswith(p.heading) for p in pieces)
    assert any("compare_groups" in p.text for p in pieces)


def test_在句號處切_一句本身太長才硬切():
    body = "這是一段完整的敘述。" * 40
    pieces = chunking.split(f"## 很長的一節\n{body}")
    assert len(pieces) > 1
    assert all(p.text.endswith("。") for p in pieces)
    long_line = chunking.split("## 甲\n" + "字" * (chunking.PIECE_CHARS * 2 + 5))
    assert all(len(p.text) <= chunking.PIECE_CHARS for p in long_line)


# ── 入庫與檢索 ────────────────────────────────────────────────────

def test_入庫之後查得到而且向量筆數對得上(kb):
    store, index = kb
    entry = store.add("L008 退貨率偏高的成因", REPORT, question="L008 退貨率偏高")
    added = index.add(entry.id)

    assert added == len(chunking.split(REPORT))
    assert len(store.entries()) == 1

    hits = index.search("退貨率偏高要怎麼找出是哪個參數")
    assert hits and hits[0]["entry_id"] == entry.id
    assert hits[0]["source"].startswith("L008")     # 出處要看得出是哪份報告
    assert hits[0]["text"] == REPORT                # 小段比對、整份交付


def test_同一份文件只回一次_多份各自回整份(kb):
    store, index = kb
    a = store.add("A", REPORT)
    b = store.add("B", OTHER)
    index.add(a.id)
    index.add(b.id)
    hits = index.search("退貨率 門檻 產線 攔截")
    ids = [h["entry_id"] for h in hits]
    assert len(ids) == len(set(ids)) == 2
    assert {h["text"] for h in hits} == {REPORT, OTHER}


def test_索引會落地下次開起來還在(kb, tmp_path):
    store, index = kb
    entry = store.add("報告", REPORT)
    index.add(entry.id)

    fresh = Index(store=Store(tmp_path), embedder=FakeEmbedder(), base_dir=tmp_path)
    assert fresh.search("退貨率")


def test_移除之後就撈不到了(kb):
    store, index = kb
    a = store.add("A", REPORT)
    b = store.add("B", OTHER)
    index.add(a.id)
    index.add(b.id)

    dropped = index.remove(a.id)
    store.remove(a.id)

    assert dropped == len(chunking.split(REPORT))
    assert all(h["entry_id"] != a.id for h in index.search("退貨率"))
    assert [e.id for e in store.entries()] == [b.id]


def test_空的知識庫回空清單不是報錯(kb):
    _, index = kb
    assert index.search("任何問題") == []


def test_索引壞掉可以照報告重建(kb):
    store, index = kb
    entry = store.add("報告", REPORT)
    index.add(entry.id)

    total = index.rebuild()
    assert total == len(chunking.split(REPORT))
    assert index.search("退貨率")


def test_找不到相關的就回空不要硬給(kb):
    """給模型不相干的片段比給空的更糟 —— 它會當成線索。"""
    store, index = kb
    entry = store.add("報告", REPORT)
    index.add(entry.id)
    assert index.search("xyzzy") == []


# ── 語料的邊界 ────────────────────────────────────────────────────

def test_入庫是人挑的不是系統自動收():
    """對話流程只准讀語料,不准寫 —— 哪份報告值得留下來由人決定。"""
    import pathlib

    forbidden = ("knowledge.store", "knowledge import store", "Store(",
                 "Index(", ".rebuild(")
    for path in pathlib.Path("orchestrator").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in source, f"{path} 不該碰語料的寫入({token})"
        # 從 knowledge 匯入的,只能是唯讀的入口:檢索、方法清單
        import re
        for line in re.findall(r"^\s*(?:from knowledge\S* import .+|import knowledge\S*)$",
                               source, flags=re.MULTILINE):
            names = {n.strip() for n in line.split(" import ", 1)[-1].split(",")}
            assert names <= {"retrieve_cases", "method_catalog"}, f"{path}:{line.strip()}"


def test_分析方法骨架帶著適用條件工具名與審核項目():
    """適用條件讓模型判斷該不該照這份做;工具名要跟 roles.SUBMIT 一致,
    分析者才知道要呼叫哪個;審核項目是 review 的檢查清單。
    骨架不能有「##」開頭的行:那是報告格式的示範,寫成真的標題會把骨架切亂。"""
    from pathlib import Path
    from orchestrator import roles
    from scripts.seed_knowledge import parse
    for path in Path("knowledge/source/method").glob("*.md"):
        _, text = parse(path.read_text(encoding="utf-8"))
        assert "適用" in text and "審核要檢查" in text
        assert not any(line.startswith("## ") for line in text.splitlines()), path.name
    method = Path("knowledge/source/method/threshold_method.md").read_text(encoding="utf-8")
    assert roles.SUBMIT in method


def test_入庫腳本取標題():
    from scripts.seed_knowledge import title_of
    assert title_of("# 分析方法:X\n\n內容", "fallback") == "分析方法:X"
    assert title_of("沒有標題", "fallback") == "fallback"


def test_知識庫跟原稿一致():
    """knowledge/base/ 整包進版控、跟著 image 走。改了原稿卻忘了重新入庫,
    image 帶走的就是舊內容 —— 跑 python -m scripts.seed_knowledge --prune 再 commit。"""
    from knowledge.store import Store
    from scripts.seed_knowledge import sources, title_of
    store = Store()
    stored = {e.title: e for e in store.entries()}
    titles = set()
    for path, kind, _meta, body in sources():
        title = title_of(body, path.stem)
        titles.add(title)
        assert title in stored, f"{title} 還沒入庫"
        assert store.text(stored[title].id) == body, f"{title} 改過但沒重新入庫"
        assert stored[title].kind == kind, f"{title} 的類別跟原稿資料夾不一致"
    assert set(stored) == titles, f"知識庫裡有原稿沒有的文件:{set(stored) - titles}"


def test_原稿的front_matter不會入庫():
    """評估標註(應該撈到它的問題)給模型看到,就等於把考題答案寫在參考資料裡。"""
    from scripts.seed_knowledge import parse
    meta, body = parse("---\nkind: method\nshould_retrieve:\n- 問一\n- 問二\n---\n# 標題\n內容")
    assert meta == {"kind": "method", "should_retrieve": ["問一", "問二"]}
    assert body == "# 標題\n內容"
    assert parse("# 沒有 front matter")[1] == "# 沒有 front matter"


def test_每份原稿都有類別與評估標註():
    from scripts.seed_knowledge import sources
    for path, _kind, meta, _body in sources():
        assert meta.get("kind") in ("method", "background", "example"), path.name
        labels = meta.get("decoy_for") if path.parent.name == "distractor" else meta.get("should_retrieve")
        assert labels, f"{path.name} 沒有評估標註"


def test_資料組1的答案不在知識庫裡():
    """資料組 1 是 demo 的標準題,也會被評估。知識庫直接給答案,評估就沒有意義。"""
    from knowledge.store import Store
    store = Store()
    for entry in store.entries():
        text = store.text(entry.id)
        assert "sensor_B5" not in text and "48.2" not in text, entry.title


def test_模型讀到的文字不再把固定偏移說成收門檻():
    """實跑時模型選了窄誘答(固定偏移、全廠代價最小):工具說明寫「固定偏移 → 處置是收門檻」,
    題目又問「收緊哪個卡控標準」,它就推到固定偏移那一項。標準解的意思相反 ——
    持續漂移才是成因,固定偏移是那條產線本來就不同。模型讀得到的每一處都要一致。"""
    from pathlib import Path
    from domain.prompts import TOOL_GUIDE, TOOL_SPECS
    texts = {"TOOL_GUIDE": TOOL_GUIDE,
             "TOOL_SPECS": " ".join(t["description"] for t in TOOL_SPECS),
             "骨架": Path("knowledge/source/method/threshold_method.md").read_text(encoding="utf-8")}
    for name, text in texts.items():
        assert "處置是收門檻" not in text and "→ 收門檻" not in text, name
        # 「固定偏移」看報告的人看不懂,模型會照抄進報告 —— 一律用白話
        assert "固定偏移" not in text, f"{name} 還在用「固定偏移」"
        assert "不是" in text and "成因" in text, f"{name} 沒講清楚固定偏移不是成因"


def test_分析方法與範例分開算名額_範例再多也擠不掉分析方法(kb):
    """範例的開頭就是題目,跟新題目的相似度天生比分析方法高;只取總分前幾名的話,
    範例一多就把分析方法全擠出去,模型拿不到方法。"""
    from knowledge.index import EXAMPLE_K, METHOD_K
    store, index = kb
    for i in range(2):
        e = store.add(f"分析方法:第{i}份", OTHER)
        index.add(e.id)
    for i in range(5):
        e = store.add(f"範例{i}", REPORT)            # 跟查詢更像
        index.add(e.id)
    hits = index.search("退貨率偏高 門檻 產線 攔截 比對")
    kinds = [h["kind"] for h in hits]
    assert kinds.count("method") == METHOD_K
    assert kinds.count("example") == EXAMPLE_K
    assert kinds[:METHOD_K] == ["method"] * METHOD_K     # 分析方法排前面


# ── Cross-Encoder Rerank ────────────────────────────────────────────

class FakeReranker:
    """依全文裡有沒有指定的字打分數。夠驗流程,不代表語意品質。"""

    def __init__(self, scores: dict[str, float], broken: bool = False):
        self.scores, self.broken, self.calls = scores, broken, 0

    def score(self, query, texts):
        self.calls += 1
        if self.broken:
            raise RuntimeError("模型掛了")
        return [next((s for key, s in self.scores.items() if key in t), -5.0) for t in texts]


def _two_methods(tmp_path, reranker):
    store = Store(tmp_path)
    index = Index(store=store, embedder=FakeEmbedder(), base_dir=tmp_path, reranker=reranker)
    near = store.add("分析方法:像", REPORT, kind="method")      # 跟查詢字面更像
    far = store.add("分析方法:遠", OTHER, kind="method")
    index.add(near.id)
    index.add(far.id)
    return index, near, far


def test_Rerank_會改變順序_交出去的仍是全文(tmp_path):
    index, near, far = _two_methods(tmp_path, FakeReranker({"時序": 2.0, "sensor_K3": 0.5}))
    hits = index.search("退貨率偏高 門檻 產線 攔截 比對")
    assert [h["entry_id"] for h in hits] == [far.id, near.id]     # 字面像的不一定排前面
    assert hits[0]["text"] == OTHER and hits[0]["rerank_score"] == 2.0


def test_Rerank_分數低於門檻的不交(tmp_path):
    from knowledge.index import RERANK_MIN
    index, near, far = _two_methods(tmp_path, FakeReranker({"時序": RERANK_MIN - 1, "sensor_K3": 0.5}))
    assert [h["entry_id"] for h in index.search("退貨率偏高 門檻 產線")] == [near.id]


def test_沒搜到時列出最接近的一份_看得出卡在哪道門檻(tmp_path):
    from knowledge.index import RERANK_MIN
    # 過了相似度門檻、沒過 Rerank 門檻:最接近的是 Rerank 分數最高的那份
    index, near, far = _two_methods(tmp_path / "a", FakeReranker({"時序": RERANK_MIN - 0.5,
                                                                  "sensor_K3": RERANK_MIN - 2}))
    result = index.search_detail("退貨率偏高 門檻 產線")
    assert result["hits"] == []
    assert result["nearest"]["entry_id"] == far.id
    assert result["nearest"]["rerank_score"] == RERANK_MIN - 0.5
    # 連相似度門檻都沒過:最接近的是相似度最高的那份,沒有 Rerank 分數
    index, near, far = _two_methods(tmp_path / "b", FakeReranker({}))
    result = index.search_detail("xyzzy")
    assert result["hits"] == [] and result["nearest"]["rerank_score"] is None
    # 有交出東西時不列最接近的
    index, near, far = _two_methods(tmp_path / "c", FakeReranker({"時序": 1.0, "sensor_K3": 1.0}))
    result = index.search_detail("退貨率偏高 門檻 產線")
    assert result["hits"] and result["nearest"] is None


def test_Rerank_模型出錯就退回BiEncoder排序(tmp_path):
    reranker = FakeReranker({}, broken=True)
    index, near, far = _two_methods(tmp_path, reranker)
    hits = index.search("退貨率偏高 門檻 產線 攔截 比對")
    assert reranker.calls == 1
    assert [h["entry_id"] for h in hits] == [near.id, far.id]
    assert all(h["rerank_score"] is None for h in hits)


def test_Rerank_之後名額仍照類別(tmp_path):
    from knowledge.index import EXAMPLE_K, METHOD_K
    store = Store(tmp_path)
    index = Index(store=store, embedder=FakeEmbedder(), base_dir=tmp_path,
                  reranker=FakeReranker({"L008": 1.0, "時序": 0.0}))
    for i in range(3):
        index.add(store.add(f"分析方法:第{i}份", OTHER, kind="method").id)
    for i in range(5):
        index.add(store.add(f"範例{i}", REPORT, kind="example").id)    # Rerank 分數都比方法高
    kinds = [h["kind"] for h in index.search("退貨率偏高 門檻 產線 攔截 比對")]
    assert kinds == ["method"] * METHOD_K + ["example"] * EXAMPLE_K


def test_知識庫的文件會進image_不被dockerignore擋掉():
    """.dockerignore 有一行 *.md 擋掉所有 md。知識庫的文件是 md,沒有例外的話
    image 裡只剩索引、沒有原文,撈到之後交不出全文。"""
    from pathlib import Path
    rules = Path(".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "*.md" in rules
    assert "!knowledge/base/reports/*.md" in rules
    assert rules.index("!knowledge/base/reports/*.md") > rules.index("*.md")   # 例外要寫在後面才生效
    assert not any(r.strip().rstrip("/") == "knowledge/base" for r in rules)


def test_方法清單只收分析方法_取標題適用不適用三行(tmp_path):
    from knowledge.index import method_catalog
    store = Store(tmp_path)
    store.add("分析方法:訂門檻", "# 分析方法:訂門檻\n\n適用:問題出在哪。\n只問數字的題目不適用。\n\n步驟:\n1. 載入",
              kind="method")
    store.add("分析方法:查詢題", "# 分析方法:查詢題\n\n適用:查一個數字。\n不適用:找成因。\n", kind="method")
    store.add("背景知識:分群", "# 背景知識:分群\n\n適用情境:沒有標籤。\n", kind="background")
    catalog = method_catalog(store)
    assert [m["source"] for m in catalog] == ["分析方法:訂門檻", "分析方法:查詢題"]
    first, second = catalog
    assert first["applies"] == "適用:問題出在哪。"
    assert first["not_applies"] == "只問數字的題目不適用。"          # 沒有「不適用:」開頭時,找寫著不適用的那句
    assert second["not_applies"] == "不適用:找成因。"
    assert "1. 載入" in first["text"]                                  # 全文帶著,選到時直接補


def test_專案的方法清單每份都有適用():
    from knowledge.index import method_catalog
    catalog = method_catalog()
    assert len(catalog) == 7
    assert all(m["applies"].startswith("適用") for m in catalog)



# ── 記憶體夠不夠跑 Rerank(capacity.py)──────────────────────────────

@pytest.fixture
def mem(tmp_path, monkeypatch):
    """把三個記憶體來源都指到暫存檔;沒寫的來源就是讀不到。"""
    from knowledge import capacity
    paths = {"v2": tmp_path / "memory.max", "v1": tmp_path / "limit_in_bytes", "meminfo": tmp_path / "meminfo"}
    monkeypatch.setattr(capacity, "CGROUP_V2", paths["v2"])
    monkeypatch.setattr(capacity, "CGROUP_V1", paths["v1"])
    monkeypatch.setattr(capacity, "MEMINFO", paths["meminfo"])
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_MEMORY_SIZE", raising=False)
    capacity.rerank_enabled.cache_clear()
    yield capacity, paths
    capacity.rerank_enabled.cache_clear()


GB = 2**30


def test_可用記憶體取容器上限_Lambda設定_系統總量三者最小(mem, monkeypatch):
    capacity, p = mem
    p["meminfo"].write_text(f"MemTotal:       {48 * GB // 1024} kB\nMemFree: 1 kB\n")
    assert capacity.available_memory() == 48 * GB                       # 只有主機總量
    p["v2"].write_text(str(3008 * 2**20))                               # docker run --memory 3008m
    assert capacity.available_memory() == 3008 * 2**20
    p["v2"].write_text("max")                                           # cgroup v2 沒設上限
    p["v1"].write_text(str(2**63 - 4096))                               # cgroup v1 沒設上限
    assert capacity.available_memory() == 48 * GB
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_MEMORY_SIZE", "3008")       # Lambda
    assert capacity.available_memory() == 3008 * 2**20


def test_不足6GB不開Rerank_6GB以上或讀不到才開(mem):
    capacity, p = mem
    assert capacity.available_memory() is None and capacity.rerank_enabled()   # Windows 開發機
    for size, expect in [(6 * GB - 1, False), (6 * GB, True)]:
        p["v2"].write_text(str(size))
        capacity.rerank_enabled.cache_clear()
        assert capacity.rerank_enabled() is expect
    p["v2"].write_text(str(3008 * 2**20))
    capacity.rerank_enabled.cache_clear()
    assert capacity.describe() == {"rerank": False, "memory_gb": 2.9, "rerank_min_gb": 6}


def test_記憶體不足時不載入Rerank模型(monkeypatch):
    from knowledge import rerank
    monkeypatch.setattr(rerank, "_TRIED", False)
    monkeypatch.setattr(rerank, "_DEFAULT", None)
    monkeypatch.setattr(rerank, "rerank_enabled", lambda: False)
    monkeypatch.setattr(rerank, "JinaReranker", lambda: (_ for _ in ()).throw(AssertionError("不該載入")))
    assert rerank.default_reranker() is None


def test_同時第一次取Rerank模型_都要等載入完成拿到同一份(monkeypatch):
    """服務啟動時背景暖機正在載入,這時進來的檢索不可以拿到 None(會悄悄變成沒有 Rerank)。"""
    import threading
    import time
    from knowledge import rerank
    monkeypatch.setattr(rerank, "_TRIED", False)
    monkeypatch.setattr(rerank, "_DEFAULT", None)
    monkeypatch.setattr(rerank, "rerank_enabled", lambda: True)

    class Slow:
        def __init__(self):
            time.sleep(0.3)

    monkeypatch.setattr(rerank, "JinaReranker", Slow)
    got = []
    threads = [threading.Thread(target=lambda: got.append(rerank.default_reranker())) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(got) == 3 and all(isinstance(g, Slow) for g in got) and len({id(g) for g in got}) == 1
