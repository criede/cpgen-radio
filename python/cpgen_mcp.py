"""cpgen's MCP server (phase 2 of the assistant plan, "file mode"): lets an MCP client -
Claude Desktop, another chat app, a local model host - read a cpgen configuration, diagnose
a codeplug, compute recommendations and, after the user confirmed a shown diff, write the
change. stdio transport only: the client starts this process itself, so there is no port,
no login and nothing reachable from the network (decision in the plan).

The model never computes capacities: every number comes from the same code a generation run
uses (codeplug_advisor -> cpgen.assemble_codeplug). Writes go through config_store (lock,
hash check against the state the proposal was computed on, backup, change log with actor
"mcp"). Secrets are masked in everything returned. There is deliberately no cache
refresh/invalidate tool.

While the GUI has the same file open, a write here is not seen by the GUI's unsaved form;
the GUI bridge (phase 3, named pipe) will route writes through the GUI instead. Until then
the server instructions tell the model to ask the user to close or reload the GUI.

Start: `python cpgen_mcp.py [--config PATH] [--no-generate]` (packaged: `cpgen-mcp`).
Everything cpgen prints goes to stderr while a tool runs - stdout is the protocol channel."""

from __future__ import annotations

import argparse
import contextlib
import copy
import functools
import itertools
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import codeplug as codeplug_module
import config
import config_store
import config_tools
import device_models
import i18n

# Same layout as config_gui.DOCS_DIR: the repository root in a checkout, the bundled "docs"
# folder in the packaged app (build_portable.py puts the documents and assistant.md there).
_FROZEN = getattr(sys, "frozen", False)
DOCS_DIR = Path(getattr(sys, "_MEIPASS", ".")) / "docs" if _FROZEN else Path(__file__).resolve().parent.parent
ASSISTANT_GUIDE = DOCS_DIR / "assistant.md" if _FROZEN else DOCS_DIR / "docs" / "assistant.md"
DOCUMENTS = {"README": DOCS_DIR / "README.md", "FEATURES": DOCS_DIR / "FEATURES.md", "QUICKSTART": DOCS_DIR / "QUICKSTART.md"}

INSTRUCTIONS = """\
You help a radio amateur configure cpgen, a generator for DMR/FM codeplugs (AnyTone, OpenGD77,
Hytera, VGC, RadioFoundry) built from live repeater data plus the user's YAML configuration.

Rules:
- Start with get_guide("overview") if you have not read it in this conversation.
- Never compute device capacities or channel counts yourself: call diagnose, suggest_fixes,
  suggest_expansions or propose_change (they simulate the real generation) and quote their numbers.
- Before apply_proposal, show the user the proposal's summary, its numbers and its diff, and
  apply only after the user explicitly agreed. Pass the user's reason.
- Keep the user's evident intent (summarize_intent): prefer shrinking far zones over dropping
  the home area; say what a proposal costs (channels lost).
- Name your sources: tool results, or the guide/document sections you read.
- If the cpgen GUI is open on the same file, ask the user to close it or reload the file after
  a change (it does not see writes from here yet).
- Secrets are masked ("***"); never ask the user to paste tokens into the chat.
- Business radio (Betriebsfunk, "business_radio") is never configured from here - no tool
  changes it, every proposal touching it is refused. Point the user to the cpgen GUI.
"""


@dataclass
class _Proposal:
    change: config_tools.ConfigChange
    base: dict[str, Any]
    base_sha: str
    codeplug: str


class CpgenMcp:
    """State of one server process: the config file, proposals computed so far (by id), and
    an advisor reused while the file is unchanged (the shared generation context - talkgroup
    catalog, OV data - is loaded once)."""

    def __init__(self, config_path: Path, *, allow_generate: bool = True):
        self.config_path = config_path
        self.allow_generate = allow_generate
        self.proposals: dict[str, _Proposal] = {}
        self._ids = itertools.count(1)
        self._advisor: Any = None
        self._advisor_sha: str | None = None

    # --- helpers -----------------------------------------------------------------------------

    def read(self) -> tuple[dict[str, Any], str]:
        return config_store.read_config(self.config_path)

    def advisor(self, data: dict[str, Any], sha: str):
        import codeplug_advisor

        if self._advisor is None or self._advisor_sha != sha:
            self._advisor = codeplug_advisor.Advisor(data)
            self._advisor_sha = sha
        else:
            self._advisor.data = data
        return self._advisor

    def _store(self, change: config_tools.ConfigChange, base: dict[str, Any], sha: str, codeplug: str) -> str:
        # Every proposal passes here: none may touch business radio (DECISIONS #627).
        config_tools.ensure_business_radio_untouched(base, change.data)
        proposal_id = f"p{next(self._ids)}"
        self.proposals[proposal_id] = _Proposal(change, base, sha, codeplug)
        return proposal_id

    def _recommendations(self, recs, base: dict[str, Any], sha: str, codeplug: str) -> list[dict[str, Any]]:
        result = []
        for rec in recs:
            proposal_id = self._store(rec.change, base, sha, codeplug)
            result.append({"proposal_id": proposal_id, **rec.as_dict(base)})
        return result

    # --- tools -------------------------------------------------------------------------------

    def list_codeplugs(self) -> list[dict[str, Any]]:
        data, _ = self.read()
        return [
            {
                "name": config_tools.codeplug_name(entry),
                "manufacturer": entry.get("manufacturer") or "Anytone",
                "model": entry.get("model"),
            }
            for entry in data.get("codeplugs") or [] if isinstance(entry, dict)
        ]

    def list_devices(self, manufacturer: str = "") -> list[dict[str, Any]]:
        makers = [name for name in device_models.MANUFACTURERS
                  if not manufacturer or name.lower() == manufacturer.strip().lower()]
        if not makers:
            raise ValueError(f"unknown manufacturer {manufacturer!r}; known: {', '.join(device_models.MANUFACTURERS)}")
        return [device_models.device_info(name, model)
                for name in makers for model in device_models.manufacturer_models(name).values()]

    def get_device(self, codeplug: str) -> dict[str, Any]:
        data, _ = self.read()
        entry = data["codeplugs"][config_tools.find_codeplug(data, codeplug)]
        manufacturer, name = entry.get("manufacturer") or "Anytone", str(entry.get("model") or "")
        model = device_models.device_model(manufacturer, name)
        if model is None:
            raise ValueError(f"{codeplug} is set to an unknown radio: {manufacturer} {name!r}; see list_devices")
        return device_models.device_info(manufacturer, model)

    def get_config(self, section: str = "") -> Any:
        data, _ = self.read()
        masked = config_tools.masked(data)
        return masked.get(section) if section else masked

    def summarize_intent(self, codeplug: str = "") -> list[str]:
        data, _ = self.read()
        return [i18n.render(m, i18n.english) for m in config_tools.summarize_intent(data, codeplug or None)]

    def diagnose(self, codeplug: str) -> dict[str, Any]:
        data, sha = self.read()
        return self.advisor(data, sha).simulate(data, codeplug).as_dict()

    def explain_repeater(self, codeplug: str, callsign: str) -> list[dict[str, Any]]:
        data, sha = self.read()
        return self.advisor(data, sha).explain(codeplug, callsign)

    def suggest_fixes(self, codeplug: str) -> dict[str, Any]:
        data, sha = self.read()
        baseline, recs = self.advisor(data, sha).suggest_fixes(codeplug)
        return {"current": baseline.as_dict(), "proposals": self._recommendations(recs, data, sha, codeplug)}

    def suggest_expansions(self, codeplug: str) -> dict[str, Any]:
        data, sha = self.read()
        baseline, recs = self.advisor(data, sha).suggest_expansions(codeplug)
        return {"current": baseline.as_dict(), "proposals": self._recommendations(recs, data, sha, codeplug)}

    OPERATIONS = {
        "set_countries": ("countries",),
        "remove_country": ("country",),
        "set_geo_zone_radius": ("zone_name", "radius_km"),
        "remove_dok_zone": ("dok",),
        "remove_distrikt_zone": ("distrikt",),
        "set_dok_neighbor_degree": ("degree",),
        "exclude_repeater": ("callsign",),
        "set_zone_option": ("key", "value"),
        "add_dok_zone": ("dok",),
        "add_distrikt_zone": ("distrikt",),
        "set_zone_flag": ("flag", "kind", "zone", "on"),
        "set_geo_zone": ("zone",),
        "remove_geo_zone": ("zone_name",),
        "set_geo_zone_enabled": ("zone_name", "on"),
        "set_codeplug_field": ("key", "value"),
        "set_device": ("manufacturer", "model"),
        "add_codeplug": ("callsign", "device_id", "manufacturer", "model"),
        "copy_codeplug": ("device_id",),
        "remove_codeplug": (),
    }

    def _built(self, codeplug: str):
        data, sha = self.read()
        result = self.advisor(data, sha).simulate(data, codeplug)
        if not result.ok:
            raise ValueError(f"the codeplug could not be built: {result.failure}")
        return result

    def list_zones(self, codeplug: str) -> dict[str, Any]:
        result = self._built(codeplug)
        import codeplug_analysis

        return {"approximate": result.approximate, "zones": codeplug_analysis.zone_listing(result.built)}

    def get_zone(self, codeplug: str, zone: str) -> dict[str, Any]:
        import codeplug_analysis

        return codeplug_analysis.zone_detail(self._built(codeplug).built, zone)

    def zone_repeaters(self, codeplug: str, recompute: bool = False) -> dict[str, Any]:
        """From the last generation's snapshot (a refused one has it too), else simulated."""
        import codeplug_analysis
        import cpgen

        data, sha = self.read()
        entry = data["codeplugs"][config_tools.find_codeplug(data, codeplug)]
        folder = codeplug_module.output_folder_name(config_tools.codeplug_name(entry))
        # The folder name comes from the config, which may be someone else's (DECISIONS #518).
        if not recompute and cpgen.is_safe_output_name(folder):
            directory = config.CpgenConfig.from_dict(copy.deepcopy(data)).output_dir / folder
            snapshot = cpgen._read_previous_snapshot(directory) or {}
            if counts := snapshot.get("zone_repeaters"):
                generated = (directory / cpgen.VIEW_SNAPSHOT_FILENAME).stat().st_mtime
                return {
                    "source": "last generation",
                    "generated_at": datetime.fromtimestamp(generated).isoformat(timespec="seconds"),
                    "config_changed_since": snapshot.get("source_config_sha256") != sha, **counts,
                }
        result = self._built(codeplug)
        return {"source": "simulation", "approximate": result.approximate,
                **codeplug_analysis.zone_repeater_counts(result.built, result.model)}

    def zone_options(self, codeplug: str) -> dict[str, Any]:
        data, _ = self.read()
        return {key: {"default": default, "current": config_tools.effective_zone_value(data, codeplug or None, key)}
                for key, default in config_tools.zone_options().items()}

    def propose_change(self, codeplug: str, operation: str, arguments: dict[str, Any], simulate: bool = True) -> dict[str, Any]:
        if operation not in self.OPERATIONS:
            raise ValueError(f"unknown operation {operation!r}; known: {', '.join(sorted(self.OPERATIONS))}")
        missing = [name for name in self.OPERATIONS[operation] if name not in arguments]
        if missing:
            raise ValueError(f"{operation} needs {', '.join(missing)}")
        if (operation == "set_zone_option" and arguments.get("key") in config_tools.TRANSMIT_CONFIRM_ZONE_OPTIONS
                and arguments.get("value")):
            raise ValueError(
                f"{arguments['key']} lets the radio transmit on a license-free band (forbidden in Germany): "
                "only the user can switch it on, in the cpgen GUI, after its confirmation"
            )
        data, sha = self.read()
        function = getattr(config_tools, operation)
        change = function(data, codeplug, *(arguments[name] for name in self.OPERATIONS[operation]))
        proposal_id = self._store(change, data, sha, codeplug)
        result = {"proposal_id": proposal_id, **change.as_dict(data)}
        # A new or copied codeplug is simulated under its own name; a removed one not at all.
        target = change.target if operation in ("add_codeplug", "copy_codeplug") else codeplug
        if simulate and operation != "remove_codeplug":
            simulation = self.advisor(data, sha).simulate(change.data, target)
            result["simulation"] = simulation.as_dict()
        return result

    def apply_proposal(self, proposal_id: str, reason: str = "") -> dict[str, Any]:
        proposal = self.proposals.get(proposal_id)
        if proposal is None:
            raise ValueError(f"unknown proposal {proposal_id!r}")
        config_tools.ensure_business_radio_untouched(proposal.base, proposal.change.data)
        try:
            new_sha = config_store.write_config(
                self.config_path, proposal.change.data, expected_sha256=proposal.base_sha,
            )
        except config_store.ConfigChangedError as exc:
            raise ValueError(
                "the configuration file changed since this proposal was computed - compute it again"
            ) from exc
        config_store.append_change_log(
            self.config_path, actor="mcp", summary=proposal.change.summary, reason=reason,
            details={"diff": config_tools.config_diff(proposal.base, proposal.change.data)},
        )
        self.proposals = {key: value for key, value in self.proposals.items() if value.base_sha != proposal.base_sha}
        return {
            "applied": proposal.change.summary_text(i18n.english),
            "config_sha256": new_sha,
            "next": "generate (or ask the user to generate in the GUI) to build the codeplug with it",
        }

    def generate(self, codeplug: str = "") -> dict[str, Any]:
        if not self.allow_generate:
            raise ValueError("generation is switched off for this server (--no-generate)")
        import cpgen

        exit_code = cpgen.main(config_path=self.config_path, only=codeplug or None)
        cpgen_config = config.CpgenConfig.load(self.config_path)
        logs = {}
        names = [codeplug] if codeplug else [entry["name"] for entry in self.list_codeplugs()]
        for name in names:
            log_path = cpgen_config.output_dir / codeplug_module.output_folder_name(name) / cpgen.LOG_FILENAME
            try:
                lines = log_path.read_text(encoding="utf-8").splitlines()
            except OSError:
                lines = []
            logs[name] = lines[-25:]
        return {"exit_code": exit_code, "output_dir": str(cpgen_config.output_dir), "log_tail": logs}

    def read_change_log(self, limit: int = 20) -> list[dict[str, Any]]:
        entries = config_store.read_change_log(self.config_path, limit)
        return [{**entry, "summary": i18n.render(entry.get("summary", ""), i18n.english, separator="; ")} for entry in entries]


# --- guide (knowledge layer) -------------------------------------------------------------------

def _sections(text: str, level: int = 2) -> dict[str, str]:
    """Markdown sections by heading of `level` (## ...), heading text -> section text."""
    marker = "#" * level + " "
    result: dict[str, str] = {}
    current: str | None = None
    lines: list[str] = []
    for line in text.splitlines():
        if line.startswith(marker):
            if current is not None:
                result[current] = "\n".join(lines).strip()
            current = line[len(marker):].strip()
            lines = [line]
        elif current is not None:
            lines.append(line)
    if current is not None:
        result[current] = "\n".join(lines).strip()
    return result


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def guide_topics() -> dict[str, str]:
    try:
        text = ASSISTANT_GUIDE.read_text(encoding="utf-8")
    except OSError:
        return {}
    return {_slug(title): body for title, body in _sections(text).items()}


def get_guide(topic: str = "") -> str:
    topics = guide_topics()
    if not topic or topic not in topics:
        listing = ", ".join(sorted(topics)) or "(guide file missing)"
        prefix = f"Unknown topic {topic!r}. " if topic else ""
        return f"{prefix}Topics: {listing}. Documents for read_document: {', '.join(DOCUMENTS)}."
    return topics[topic]


def read_document(document: str, heading: str = "") -> str:
    """A section of README/FEATURES/QUICKSTART (cut at runtime, so always current); without a
    heading, the list of its section headings."""
    path = DOCUMENTS.get(document.upper())
    if path is None:
        return f"Unknown document {document!r}; known: {', '.join(DOCUMENTS)}"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return f"{document} is not available in this installation."
    sections = {**_sections(text, 2), **_sections(text, 3)}
    if not heading:
        return "Sections: " + " | ".join(sections)
    for title, body in sections.items():
        if title.lower() == heading.lower() or _slug(title) == _slug(heading):
            return body
    return f"No section {heading!r}. Sections: " + " | ".join(sections)


# --- server ------------------------------------------------------------------------------------

def build_server(state: CpgenMcp):
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    server = MCPServer(name="cpgen", instructions=INSTRUCTIONS)

    def quiet(function):
        """cpgen prints progress to stdout - the protocol channel here. Run every tool with
        stdout redirected to stderr (the client shows stderr as the server log)."""
        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            with contextlib.redirect_stdout(sys.stderr):
                try:
                    return function(*args, **kwargs)
                except (ValueError, KeyError, config.CpgenConfigError) as exc:
                    # A handled refusal (unknown codeplug, stale proposal, ...): the model must
                    # see the reason - any other exception is shown only as "error executing".
                    raise ToolError(str(exc.args[0] if isinstance(exc, KeyError) and exc.args else exc)) from exc
        return wrapper

    @server.tool()
    @quiet
    def list_codeplugs() -> list[dict[str, Any]]:
        """The configured codeplugs: name (CALLSIGN-DEVICE), manufacturer, model."""
        return state.list_codeplugs()

    @server.tool()
    @quiet
    def list_devices(manufacturer: str = "") -> list[dict[str, Any]]:
        """Every radio cpgen can build for (all, or one manufacturer's): device limits (channels, zones, channels per
        zone, contacts, scan lists, roaming, ...), bands, modes and capabilities. A limit not listed does not exist."""
        return state.list_devices(manufacturer)

    @server.tool()
    @quiet
    def get_device(codeplug: str) -> dict[str, Any]:
        """The radio one codeplug is built for, with its device limits, bands, modes and capabilities. How full each
        limit is: diagnose. Another radio: propose_change set_device."""
        return state.get_device(codeplug)

    @server.tool()
    @quiet
    def get_config(section: str = "") -> Any:
        """The configuration (secrets masked), or one top-level section of it (e.g. "zones", "codeplugs")."""
        return state.get_config(section)

    @server.tool()
    @quiet
    def summarize_intent(codeplug: str = "") -> list[str]:
        """What the configuration is evidently meant to do (countries, geo/OV/district zones, pins) - keep it when proposing changes."""
        return state.summarize_intent(codeplug)

    @server.tool()
    @quiet
    def diagnose(codeplug: str) -> dict[str, Any]:
        """Simulate the codeplug and report device-limit usage, violations, headroom and where the load comes from (zone kinds, biggest zones). Takes seconds to a minute."""
        return state.diagnose(codeplug)

    @server.tool()
    @quiet
    def explain_repeater(codeplug: str, callsign: str) -> list[dict[str, Any]]:
        """Why a repeater is in the codeplug (zones, sources) or why it is missing (filters, pins, no zone covers it)."""
        return state.explain_repeater(codeplug, callsign)

    @server.tool()
    @quiet
    def suggest_fixes(codeplug: str) -> dict[str, Any]:
        """Simulated proposals that make an over-limit codeplug fit, best first, each with proposal_id, numbers and YAML diff. Can take minutes."""
        return state.suggest_fixes(codeplug)

    @server.tool()
    @quiet
    def suggest_expansions(codeplug: str) -> dict[str, Any]:
        """Simulated proposals that use free space while keeping a 10 % reserve, each with proposal_id, numbers and diff."""
        return state.suggest_expansions(codeplug)

    @server.tool()
    @quiet
    def list_zones(codeplug: str) -> dict[str, Any]:
        """Every zone the codeplug generates now, in radio order: kind (country/geo/dok/distrikt/...), channels,
        channels it adds first, scan list / roaming / GPS roaming, countries and modes. Simulates (seconds to a minute)."""
        return state.list_zones(codeplug)

    @server.tool()
    @quiet
    def get_zone(codeplug: str, zone: str) -> dict[str, Any]:
        """One generated zone (name as list_zones gives it) with every channel: callsign, mode, network,
        frequencies, country, city, listen only, color code, sources."""
        return state.get_zone(codeplug, zone)

    @server.tool()
    @quiet
    def zone_repeaters(codeplug: str, recompute: bool = False) -> dict[str, Any]:
        """Repeaters per configured geo, DOK and Distrikt zone, before and after splitting/cutting to the device,
        and how many of them can be (scan_eligible, roaming_eligible) and are (in_scan_lists, in_roaming_lists)
        in scan and roaming lists. Read from the last generation (instant); config_changed_since tells whether the
        config file changed after it. recompute=True, or no stored numbers yet: simulates (can take minutes)."""
        return state.zone_repeaters(codeplug, recompute)

    @server.tool()
    @quiet
    def zone_options(codeplug: str = "") -> dict[str, Any]:
        """Every setting of a "zones:" block with its default and the value this codeplug uses now -
        what set_zone_option can change."""
        return state.zone_options(codeplug)

    @server.tool()
    @quiet
    def propose_change(codeplug: str, operation: str, arguments: dict[str, Any], simulate: bool = True) -> dict[str, Any]:
        """Prepare one change without writing it. operation: set_countries{countries}, remove_country{country},
        set_geo_zone_radius{zone_name, radius_km}, remove_dok_zone{dok}, remove_distrikt_zone{distrikt},
        add_dok_zone{dok}, add_distrikt_zone{distrikt}, set_dok_neighbor_degree{degree}, exclude_repeater{callsign},
        set_zone_option{key, value} (any key of zone_options; null removes it), set_zone_flag{flag: roaming|gps_roaming|
        scan_list, kind: geo|dok|distrikt, zone, on}, set_geo_zone{zone: a geo_zones entry, replaces the one with its
        name}, remove_geo_zone{zone_name}, set_geo_zone_enabled{zone_name, on}, set_codeplug_field{key: dmr_id|
        nxdn_id|aprs_ssid|aprs_symbol_table|aprs_symbol_code|aprs_via (rf|dmr|both)|tx_power (a level of the
        radio's power_levels for all channels, or auto: the lowest that reaches each repeater of a fixed-station zone,
        where the radio has automatic_power; without it the highest)|dmr_channels|
        c4fm_channels|p25_channels|nxdn_channels (true|false, RadioFoundry; the others need DMR), value; null removes it},
        set_device{manufacturer, model} (another radio for this codeplug, names as list_devices gives them),
        add_codeplug{callsign, device_id, manufacturer, model} (codeplug ignored), copy_codeplug{device_id} (a copy
        of codeplug, without business radio), remove_codeplug{} (confirm with the user first). License-free
        transmitting (pmr_tx/freenet_tx/lpd_tx true) is refused: only the GUI switches it on. Returns proposal_id,
        diff and (simulate) the result."""
        return state.propose_change(codeplug, operation, arguments, simulate)

    @server.tool()
    @quiet
    def apply_proposal(proposal_id: str, reason: str = "") -> dict[str, Any]:
        """Write a proposal into the configuration file - only after the user saw its diff and agreed. Refused if the file changed meanwhile."""
        return state.apply_proposal(proposal_id, reason)

    if state.allow_generate:
        @server.tool()
        @quiet
        def generate(codeplug: str = "") -> dict[str, Any]:
            """Generate the codeplug files (all codeplugs when empty), like the GUI's generate button. Takes minutes; returns the log tail."""
            return state.generate(codeplug)

    @server.tool()
    @quiet
    def read_change_log(limit: int = 20) -> list[dict[str, Any]]:
        """The newest configuration changes (who, what, why, diff) - user saves, recommendations, MCP."""
        return state.read_change_log(limit)

    @server.tool(name="get_guide")
    def get_guide_tool(topic: str = "") -> str:
        """How cpgen works for an assistant: without topic, the list of topics (start with "overview")."""
        return get_guide(topic)

    @server.tool(name="read_document")
    def read_document_tool(document: str, heading: str = "") -> str:
        """A section of the user documentation (README, FEATURES, QUICKSTART); without heading the list of sections."""
        return read_document(document, heading)

    @server.prompt()
    def fix_device_limits(codeplug: str) -> str:
        """Help with a codeplug the generator refused because device limits were exceeded."""
        return (
            f"The codeplug {codeplug} exceeds its device limits. Call summarize_intent and diagnose, "
            "explain where the load comes from, then call suggest_fixes and present the best proposals "
            "with their cost. Apply nothing until I choose one."
        )

    @server.prompt()
    def use_free_space(codeplug: str) -> str:
        """Ideas to use the free space of a codeplug that fits."""
        return (
            f"The codeplug {codeplug} fits its device. Call summarize_intent and suggest_expansions and "
            "show me which proposal adds the most useful channels while keeping the reserve."
        )

    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cpgen-mcp", description="cpgen MCP server (stdio).")
    parser.add_argument("--config", type=Path, help=f"configuration file (default: {config.USER_CONFIG_PATH})")
    parser.add_argument("--no-generate", action="store_true", help="do not offer the generate tool")
    args = parser.parse_args(argv)
    i18n.load_language_preference()
    allow_generate = not args.no_generate and os.environ.get("CPGEN_MCP_ALLOW_GENERATE", "1") != "0"
    state = CpgenMcp(args.config or config.USER_CONFIG_PATH, allow_generate=allow_generate)
    build_server(state).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
