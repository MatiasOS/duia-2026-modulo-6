"""The outfit assistant: the contract's ``Assistant`` on top of the graph.

    assistant = OutfitAssistant()
    state = assistant.new_state("U-2041")
    state, turn = assistant.run_turn(state, "Tengo un casamiento a la noche en enero...")

The evaluation (``eval/run_benchmark.py --assistant src.agent:OutfitAssistant``),
the API and the Streamlit page all drive it through these two methods.

The LLM is optional by design (``AGENT_LLM``):

* ``auto`` (default): use Groq when ``GROQ_API_KEY`` is set and Groq can be used; run offline
  otherwise, with ``describe()["llm_unavailable"]`` saying why when a key was set;
* ``on``: require Groq. ``AGENT_LLM=on`` or ``mode="on"`` fail at startup without a key, with a
  model Groq no longer serves, or when Groq cannot be reached or rejects the key. The admin page's
  ``on`` is checked when it is saved; if it cannot run at a later start, the assistant starts
  offline and ``describe()["llm_unavailable"]`` says why;
* ``off``: never call the LLM (rules + templates; the benchmark is reproducible offline).

An assistant that fell back stays offline until the next ``reload()`` or restart. It does not
retry on each turn: that would be a network call under the turn lock. The model check keeps the
SDK's limits (5 s to connect, 60 s to read, 2 retries), so a start without network can take a
while before it falls back.

With the LLM on, it reads the message (``understand_request``) and writes the
explanation (``generate_response``). Decisions, stock, prices and citations do
not depend on it.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from typing import Any, Optional

from eval.contract import RequestContext, Turn
from src.agent.graph import TurnGraph
from src.agent.understanding import LLMReader
from src.infra import build, manifest
from src.infra.config import Settings, load_settings
from src.infra.corpus_index import CorpusIndex
from src.infra.stock_db import StockDB
from src.rag.config import load_llm_settings, read_api_key
from src.rag.generator import Generator, build_llm
from src.rag.retriever import Retriever

LLM_MODES = ("auto", "on", "off")


def llm_mode() -> str:
    mode = (os.environ.get("AGENT_LLM") or "auto").strip().lower()
    if mode not in LLM_MODES:
        raise ValueError(f"AGENT_LLM must be one of {LLM_MODES}, got {mode!r}")
    return mode


def _read_json(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class OutfitAssistant:
    def __init__(self, settings: Optional[Settings] = None, llm: Any = None, mode: Optional[str] = None) -> None:
        """Open the storage; refuse to start on an index that is missing, empty or built with another model,
        or on a storage built from other data than ``DATA_DIR`` (``StorageMismatchError``, from its manifest).

        The error names the fix: ``python -m src.infra.build``. The assistant never rebuilds by itself:
        a reader that wrote the storage would hide which data it was built from.
        """
        from src.admin.settings import SettingsStore

        self.settings = settings or load_settings()
        self.admin = SettingsStore(self.settings.storage_dir / "admin_settings.json")
        self._llm_given = llm
        self._mode_given = mode
        self._lock = threading.Lock()
        self.rebuilding = False
        self.retriever = Retriever(CorpusIndex(self.settings.chroma_dir, self.settings.embedding_model))
        self.llm = None
        self._llm_key = None
        try:
            self.retriever.index.count()
            manifest.check(self.settings)
            self.load()
        except Exception:
            self.close()
            raise
        self.graph = TurnGraph(self)

    def close(self) -> None:
        """Release the stock base and the index files: Windows will not delete them while they are open."""
        if getattr(self, "stock_db", None) is not None:
            self.stock_db.close()
        self.retriever.index.close()

    def load(self, strict_llm: bool = False) -> None:
        """(Re)read the data and the admin settings. Called at start and after an admin change.

        Unless the admin page set the number of sheets per garment, a larger catalog gets more sheets
        per garment, about a fifth of the catalog: 8 candidates were tuned for the 12-jacket seed,
        and the ranking needs more of them to find viable combinations. The LLM mode comes from
        an explicit argument, then ``AGENT_LLM`` (``run.py --offline`` sets it), then the admin
        page. The LLM client is kept while the model and its parameters stay the same.

        The LLM is resolved before anything changes, so a load that raises leaves the assistant
        as it was. ``strict_llm`` is for the admin page saving the LLM section (see ``_resolve_llm``).
        """
        from src.admin import settings as admin_settings
        from src.agent import rules

        effective = self.admin.effective()
        mode_from_page = not (self._mode_given or os.environ.get("AGENT_LLM"))
        mode = self._mode_given or (os.environ.get("AGENT_LLM") or effective["llm"]["mode"]).lower()
        if mode not in LLM_MODES:
            raise ValueError(f"AGENT_LLM must be one of {LLM_MODES}, got {mode!r}")
        llm_settings = admin_settings.llm_settings(effective)
        llm, llm_unavailable = self._resolve_llm(mode, llm_settings, strict_llm, mode_from_page)

        admin_settings.apply(effective)
        self.effective = effective
        if getattr(self, "stock_db", None) is not None:
            self.stock_db.close()
        self._open_stock_db()
        rules.configure(effective["rules"], catalog_colors=self.stock_db.colors())
        r = effective["retrieval"]
        self.retriever.evidence_threshold = float(r["evidence_threshold"])
        self.retriever.facet_threshold = float(r["facet_threshold"])
        self.retriever.sheets_per_garment = int(r["sheets_per_garment"])
        if "sheets_per_garment" not in self.admin.overrides().get("retrieval", {}):
            products = self.stock_counts["products"]
            self.retriever.sheets_per_garment = max(self.retriever.sheets_per_garment, -(-products // 5))
        self.retriever.guides_per_query = int(r["guides_per_query"])
        self.profiles = {u["id"]: u for u in _read_json(self.settings.data_dir / "profiles.json")["users"]}
        self.popularity = _read_json(self.settings.data_dir / "popularity.json")["units_sold"]

        self.mode, self.llm_settings, self.llm_unavailable = mode, llm_settings, llm_unavailable
        self._mode_from_page = mode_from_page
        self.llm = None if mode == "off" else llm
        self._llm_key = (mode, llm_settings)
        self.llm_reader = LLMReader(self.llm) if self.llm is not None else None
        self.generator = Generator(llm=self.llm, settings=self.llm_settings) if self.llm is not None else None

    def _open_stock_db(self) -> None:
        """Open the stock base and keep its counts: ``/health`` serves those without touching the
        connection, which a catalog rebuild closes while it runs."""
        self.stock_db = StockDB(self.settings.stock_db_path)
        self.stock_counts = self.stock_db.describe()

    def _resolve_llm(self, mode: str, llm_settings: Any, strict_llm: bool,
                     mode_from_page: bool) -> tuple[Any, Optional[str]]:
        """The LLM client for ``mode`` and ``llm_settings``, and why there is none (``None`` if there is).

        An ``on`` from the argument or ``AGENT_LLM`` that cannot build the client raises, and so does
        the admin page's ``on`` when ``strict_llm``. Otherwise the admin page's ``on``, like ``auto``,
        falls back to offline with the reason, whatever building the client raised: a setting edited
        from the page, or a Groq that cannot be used, never stops the start.
        """
        llm, unavailable = self._llm_given, None
        if llm is None and mode != "off" and (mode == "on" or read_api_key()):
            if self._llm_key == (mode, llm_settings) and self.llm is not None:
                llm = self.llm
            else:
                try:
                    llm = build_llm(llm_settings)
                except Exception as error:
                    if mode == "on" and (strict_llm or not mode_from_page):
                        raise
                    llm, unavailable = None, f"{type(error).__name__}: {error}"[:300]
        return llm, unavailable

    def reload(self, rebuild: bool = False, strict_llm: bool = False) -> None:
        """Apply admin changes: settings only, or (``rebuild``) the catalog and guides as well.

        A rebuild that raises still leaves the stock base open, so the chat keeps answering:
        ``build_stock_db`` swaps the file in whole, so the file on disk is the new base or the
        previous one. The error reaches the caller, and the base and the index may then hold
        different catalogs; a caller that needs them to agree with ``data/`` rebuilds again
        (the admin API does, after putting ``data/`` back).

        Each part is recorded in the storage manifest once it is built, so the next start accepts
        a rebuild that finished and names the part that did not.

        During a rebuild ``rebuilding`` is true and ``stock_counts`` keeps the last counts, which
        ``/health`` reads without the lock.
        """
        with self._lock:
            if rebuild:
                self.rebuilding = True
                self.stock_db.close()
                try:
                    build.build_stock(self.settings)
                    build.build_index(self.settings, self.retriever.index)
                finally:
                    self.rebuilding = False
                    self._open_stock_db()
            self.load(strict_llm=strict_llm)

    def describe(self) -> dict:
        """How the assistant is running: shown by the API, the page and recorded with the benchmark.

        The prompts and the admin overrides come from the settings the last ``load()`` applied:
        ``prompt_hash`` tells two prompt texts apart, ``prompt_version`` says whether the page
        replaced the code's prompts, and ``admin_overrides`` lists only the sections whose value
        differs from the code's and runs (a saved LLM mode does not run when ``AGENT_LLM`` or the
        constructor chose the mode).
        """
        from src.admin import settings as admin_settings

        return {
            "llm": "groq" if self.llm is not None else "offline",
            "llm_mode": self.mode,
            "llm_unavailable": self.llm_unavailable,
            "agent_model": self.llm_settings.model,
            "temperature": self.llm_settings.temperature,
            "max_tokens": self.llm_settings.max_tokens,
            "prompt_version": admin_settings.prompt_version(self.effective),
            "prompt_hash": admin_settings.prompt_hash(self.effective),
            "embedding_model": self.settings.embedding_model,
            "admin_overrides": admin_settings.altered_sections(self.effective, self._mode_from_page),
        }

    def new_state(self, user_id: Optional[str] = None) -> dict:
        """The opaque state of a new conversation for ``user_id``.

        Besides the contract's ``context``, it keeps:

        * ``own_descriptions``: garment -> how the user described it;
        * ``event_text``: the user's words for an event the catalog does not model;
        * ``wedding_pending``: a wedding was named without its time of day;
        * ``excluded_colors``: jacket colors the user rejected;
        * ``optional_shirt``: "si alcanza una camisa";
        * ``shown``: combinations already offered (lists of ids), for "otra opción";
        * ``wants_shirt``: the user wants to buy a shirt too;
        * ``wanted``: trousers/shoes the user wants to buy;
        * ``pending``: what the last turn asked for, so a short reply ("M") answers it;
        * ``details``: extras of the last turn for the UI (not part of the contract).
        """
        return {
            "user_id": user_id,
            "context": RequestContext(),
            "own_descriptions": {},
            "event_text": "",
            "wedding_pending": False,
            "excluded_colors": [],
            "optional_shirt": False,
            "shown": [],
            "wants_shirt": False,
            "wanted": {},
            "pending": [],
            "turn": 0,
            "last_reply": "",
            "details": {},
        }

    def run_turn(self, state: dict, message: str) -> tuple[dict, Turn]:
        """Run one turn of the graph on a copy of ``state``; return the new state and the trace.

        Turns run one at a time: the vector store and the embedder are shared.

        The options a recommendation showed stay in ``last_options`` for «elijo la opción 2» until
        another recommendation replaces them or an ``ask_change`` drops them, since they no longer
        meet the new constraints; a ``clarify`` keeps them.
        """
        state = copy.deepcopy(state)
        state["turn"] += 1
        turn = Turn(turn_id=state["turn"], user_input=message)
        with self._lock:
            result = self.graph.run(state, message, turn)
        turn.total_duration_ms = sum(s.duration_ms for s in turn.stages)
        if turn.stages:
            last = turn.stages[-1]
            turn.total_duration_ms = max(turn.total_duration_ms, last.start_ms + last.duration_ms)

        understanding = result["understanding"]
        state["context"] = copy.deepcopy(understanding.context)
        state["own_descriptions"] = dict(understanding.own_descriptions)
        state["event_text"] = understanding.event_text
        state["wedding_pending"] = understanding.wedding_pending
        state["excluded_colors"] = list(understanding.excluded_colors)
        state["optional_shirt"] = understanding.optional_shirt
        state["wants_shirt"] = understanding.wants_shirt
        state["wanted"] = dict(understanding.wanted)
        details = result.get("details", {})
        self.forget_garments(state, details.get("unavailable", []))
        state["pending"] = list(details.get("pending", []))
        state["locked_products"] = details.get("locked_products", {})
        state["option_focus"] = details.get("option_focus")
        state["scoped_colors"] = details.get("scoped_colors", {})
        if details.get("options"):
            state["last_options"] = details["options"]
        elif turn.decision == "ask_change":
            state["last_options"] = []
        for shown in result.get("details", {}).get("shown", []):
            if shown not in state["shown"]:
                state["shown"].append(shown)
        state["last_reply"] = turn.response
        state["details"] = {**result.get("details", {}), **self.describe()}
        return state, turn

    @staticmethod
    def forget_garments(state: dict, garments: list[str]) -> None:
        """Drop from the conversation the garments the catalog has none of, once the reply said so.

        The user was told; whatever they answer next goes on with the rest instead of running
        into the same refusal. The turn that said it still shows them in its ``context``.
        """
        for garment in garments:
            state["context"].sizes.pop(garment, None)
            if garment == "shirt":
                state["wants_shirt"] = False
            else:
                state["wanted"][garment] = False
