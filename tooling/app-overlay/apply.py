#!/usr/bin/env python3
"""Re-land our own App-shell changes on a freshly synced upstream tree.

Everything here is ours, not upstream's: the system-browser hand-off (⇄ and
设置›界面›网页版), the engine-detail error text, the send-failure reason in the
diagnostics log, the turn-process red-screen fix, our package id, and the
shortcuts targetPackage that follows it.

Two modes:

  apply.py            apply what can be applied, verify the rest, exit 1 on any
                      gap that needs a human (prints where)
  apply.py --check    verify only, never write; used by CI before building

The point is to fail loudly. A step that cannot find its anchor means upstream
moved the code, and the build must stop rather than ship a package missing a
feature the user added.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

PACKAGE_ID = "io.github.ccch1mneyyy.dsh_ppp"
UPSTREAM_PACKAGE_ID = "io.github.ccch1mneyyy.dsh_app"

HERE = Path(__file__).resolve().parent
PAYLOAD = HERE / "payload"

results: list[tuple[str, str]] = []  # (step, status)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def report(step: str, status: str, fatal: bool = False) -> None:
    results.append((step, status))
    print(f"{'FAIL' if fatal else '  ok'}  {step}: {status}", file=sys.stderr)


class Gap(Exception):
    """An anchor is gone: a human has to look, and the build must not go on."""


# --- external_web.dart: a new file, so nothing upstream can move -------------

def step_external_web(root: Path, apply: bool) -> None:
    rel = root / "app/lib/ui/web/external_web.dart"
    if rel.exists() and "openLocalWebExternally" in read(rel):
        report("external_web.dart", "present")
        return
    if not apply:
        raise Gap("app/lib/ui/web/external_web.dart missing or rewritten")
    rel.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PAYLOAD / "external_web.dart", rel)
    report("external_web.dart", "written from payload")


def ensure_import(text: str, import_line: str, after: list[str]) -> str:
    if import_line in text:
        return text
    for anchor in after:
        idx = text.find(anchor)
        if idx != -1:
            end = text.find("\n", idx) + 1
            return text[:end] + import_line + "\n" + text[end:]
    # no anchor: put it with the other relative imports
    marker = "\nimport '../"
    idx = text.rfind(marker)
    if idx == -1:
        raise Gap(f"cannot place {import_line.strip()}")
    end = text.find("\n", idx + 1) + 1
    return text[:end] + import_line + "\n" + text[end:]


# --- mode_home.dart: the ⇄ button --------------------------------------------

def step_mode_home(root: Path, apply: bool) -> None:
    rel = root / "app/lib/ui/web/mode_home.dart"
    if not rel.exists():
        raise Gap("app/lib/ui/web/mode_home.dart missing")
    text = read(rel)
    changed = False
    text2 = ensure_import(text, "import 'external_web.dart';", ["import 'local_web_screen.dart';"])
    changed |= text2 != text
    text = text2
    if "openLocalWebExternally" not in text:
        old = "onPressed: () => unawaited(ref.read(uiModeProvider.notifier).set(UiMode.web)),"
        new = "onPressed: () => unawaited(openLocalWebExternally(context, ref)),"
        if text.count(old) != 1:
            raise Gap("mode_home: the ⇄ onPressed no longer reads set(UiMode.web)")
        text = text.replace(old, new)
        changed = True
    if changed and not apply:
        raise Gap("mode_home.dart needs the ⇄ hand-off (run without --check)")
    if changed:
        write(rel, text)
    report("mode_home.dart", "applied" if changed else "present")


# --- interface_page.dart: 设置›界面›网页版 ----------------------------------

def step_interface_page(root: Path, apply: bool) -> None:
    rel = root / "app/lib/ui/settings/interface_page.dart"
    if not rel.exists():
        raise Gap("app/lib/ui/settings/interface_page.dart missing")
    text = read(rel)
    changed = False
    text2 = ensure_import(text, "import '../web/external_web.dart';", ["import '../web/dsh_web_launcher.dart';"])
    changed |= text2 != text
    text = text2
    if "openLocalWebExternally" not in text:
        sig = "  static void choose(BuildContext context, WidgetRef ref, UiMode mode) {"
        guard = (
            sig
            + "\n    // 网页版 is no longer the app's home: the page opens in the system browser"
            + "\n    // and the native interface stays behind it."
            + "\n    if (mode == UiMode.web) {"
            + "\n      unawaited(openLocalWebExternally(context, ref));"
            + "\n      return;"
            + "\n    }"
        )
        if sig not in text:
            raise Gap("interface_page: choose() signature changed")
        text = text.replace(sig, guard, 1)
        changed = True
    if changed and not apply:
        raise Gap("interface_page.dart needs the 网页版 hand-off (run without --check)")
    if changed:
        write(rel, text)
    report("interface_page.dart", "applied" if changed else "present")


# --- things that are structural: verify, never rewrite ----------------------

def step_turn_process(root: Path, apply: bool) -> None:
    """No GlobalKey across the settling/settled branches, measure via a captured context.

    Upstream mounts the body under KeyedSubtree in one branch and under Padding
    in the other. A GlobalKey moved between the two in the same frame trips
    '_elements.contains(element)' and takes the whole chat subtree down.
    """
    rel = root / "app/lib/ui/chat/widgets/turn_process.dart"
    if not rel.exists():
        raise Gap("turn_process.dart missing")
    text = read(rel)
    if "_bodyContext" in text and "probe.mounted" in text:
        report("turn_process.dart", "present")
        return

    decl_old = "  final _body = GlobalKey();\n"
    decl_new = (
        "  /// The measured body's build context. A [GlobalKey] cannot hold this slot:\n"
        "  /// the settling and settled branches mount the body under different parents,\n"
        "  /// and reparenting a GlobalKey in the same frame trips the framework's\n"
        "  /// inactive-element assertion. A captured context has no such identity.\n"
        "  BuildContext? _bodyContext;\n"
    )
    probe_old = "    final box = _body.currentContext?.findRenderObject() as RenderBox?;\n"
    probe_new = (
        "    final probe = _bodyContext;\n"
        "    final box = probe != null && probe.mounted ? probe.findRenderObject() as RenderBox? : null;\n"
    )
    settle_old = "              child: KeyedSubtree(key: _body, child: body()),\n"
    settle_new = (
        "              child: Builder(builder: (context) {\n"
        "                _bodyContext = context;\n"
        "                return body();\n"
        "              }),\n"
    )
    settled_old = (
        "              child: Padding(\n"
        "                key: _body,\n"
        "                padding: const EdgeInsets.only(top: 4, bottom: 4),\n"
        "                child: StreamThread(child: body()),\n"
        "              ),\n"
    )
    settled_new = (
        "              child: Padding(\n"
        "                padding: const EdgeInsets.only(top: 4, bottom: 4),\n"
        "                child: StreamThread(child: Builder(builder: (context) {\n"
        "                  _bodyContext = context;\n"
        "                  return body();\n"
        "                })),\n"
        "              ),\n"
    )
    for old, new, what in (
        (decl_old, decl_new, "the _body GlobalKey"),
        (probe_old, probe_new, "the measurement call"),
        (settle_old, settle_new, "the settling branch"),
        (settled_old, settled_new, "the settled branch"),
    ):
        if text.count(old) != 1:
            raise Gap(
                f"turn_process.dart: {what} changed shape; re-port the red-screen fix by hand"
                " (no GlobalKey across the two branches, measure through a captured"
                " context with a mounted guard)"
            )
        text = text.replace(old, new)
    if not apply:
        raise Gap("turn_process.dart needs the red-screen fix (run without --check)")
    write(rel, text)
    report("turn_process.dart", "applied")


def step_error_text(root: Path, apply: bool) -> None:
    rel = root / "app/lib/state/chat_error_text.dart"
    if not rel.exists():
        raise Gap("app/lib/state/chat_error_text.dart missing")
    text = read(rel)
    if "_withEngineDetail" in text and "engine: " in text:
        report("chat_error_text.dart", "present")
        return
    old = "      'session/agent-busy' => appL10n.stateChatAgentBusy,\n"
    new = (
        "      // Diagnostic build: show the engine's own rejection reason, which the\n"
        "      // plain text intentionally hides.\n"
        "      'session/agent-busy' => _withEngineDetail(appL10n.stateChatAgentBusy, error),\n"
    )
    if text.count(old) != 1:
        raise Gap("chat_error_text.dart: the agent-busy arm changed shape")
    text = text.replace(old, new)
    text = text.rstrip("\n") + "\n\n" + (PAYLOAD / "with_engine_detail.dart.txt").read_text(encoding="utf-8")
    if not apply:
        raise Gap("chat_error_text.dart needs the engine-detail suffix (run without --check)")
    write(rel, text)
    report("chat_error_text.dart", "applied")


def step_error_log(root: Path, apply: bool) -> None:
    rel = root / "app/lib/state/chat_state.dart"
    if not rel.exists():
        raise Gap("app/lib/state/chat_state.dart missing")
    text = read(rel)
    if "clippedDetail" in text and "reason=" in text:
        report("chat_state.dart", "present")
        return
    old = (
        "    appErrorLog.record(\n"
        "      AppErrorSource.session,\n"
        "      'chat_send_failure stage=$stage host=$host category=$category outcome_unknown=${_outcomeUnknown(error)}',\n"
    )
    new = (PAYLOAD / "send_failure_detail.dart.txt").read_text(encoding="utf-8") + (
        "    appErrorLog.record(\n"
        "      AppErrorSource.session,\n"
        "      'chat_send_failure stage=$stage host=$host category=$category '\n"
        "      'outcome_unknown=${_outcomeUnknown(error)}'\n"
        "      '${clippedDetail.isEmpty ? '' : ' reason=${jsonEncode(clippedDetail)}'}',\n"
    )
    if text.count(old) != 1:
        raise Gap("chat_state.dart: the send-failure log line changed shape")
    text = text.replace(old, new)
    if not apply:
        raise Gap("chat_state.dart needs the reason in the diagnostics log (run without --check)")
    write(rel, text)
    report("chat_state.dart", "applied")


# --- our package id, and the two places that hardcode it --------------------

def step_shortcuts(root: Path, apply: bool) -> None:
    rel = root / "app/android/app/src/main/res/xml/shortcuts.xml"
    if not rel.exists():
        raise Gap("shortcuts.xml missing")
    text = read(rel)
    hits = text.count(f'android:targetPackage="{UPSTREAM_PACKAGE_ID}"')
    changed = False
    if f'android:targetPackage="{PACKAGE_ID}"' not in text:
        if hits == 0:
            raise Gap("shortcuts.xml: no targetPackage matched either package id")
        text = text.replace(
            f'android:targetPackage="{UPSTREAM_PACKAGE_ID}"',
            f'android:targetPackage="{PACKAGE_ID}"',
        )
        changed = True
    if changed and not apply:
        raise Gap("shortcuts.xml still names the upstream package id")
    if changed:
        write(rel, text)
    report("shortcuts.xml", f"{'applied' if changed else 'present'} ({hits} rewritten)" if changed else "present")


def step_gradle(root: Path, apply: bool) -> None:
    rel = root / "app/android/app/build.gradle.kts"
    if not rel.exists():
        raise Gap("build.gradle.kts missing")
    text = read(rel)
    changed = False
    # `namespace` stays on the Kotlin package (dsh_app) on purpose: the sources
    # under src/main/kotlin are declared in that package, and only the
    # applicationId is ours. Never rewrite it wholesale.
    decl = f'val appPackageId = "{PACKAGE_ID}"'
    if decl not in text:
        block = (
            "// The installed package name. The released app is dsh_app; these rc.5 builds install as\n"
            "// their own package so they sit next to it, with their own data dir.\n"
            + decl
            + "\n\n"
        )
        for anchor in ("val hasWholeReleaseKey", "android {"):
            if anchor in text:
                text = text.replace(anchor, block + anchor, 1)
                break
        else:
            raise Gap("build.gradle.kts: cannot place appPackageId")
        changed = True
    if "applicationId = appPackageId" not in text:
        old = f'applicationId = "{PACKAGE_ID}"'
        if old in text:
            text = text.replace(old, "applicationId = appPackageId")
            changed = True
        else:
            upstream = f'applicationId = "{UPSTREAM_PACKAGE_ID}"'
            if upstream not in text:
                raise Gap("build.gradle.kts: applicationId is no longer a literal we know")
            text = text.replace(upstream, "applicationId = appPackageId")
            changed = True
    # The shortcuts task hardcodes the target package twice: once to find it in
    # the xml (`main`), once to rewrite it for the side build (`${suffix}`).
    # Both must follow appPackageId, or a side build looks for another app.
    marker = 'android:targetPackage=\\"'
    wanted = marker + "$appPackageId"
    if text.count(wanted) != text.count(marker):
        text = text.replace(marker + PACKAGE_ID, wanted).replace(marker + UPSTREAM_PACKAGE_ID, wanted)
        if text.count(wanted) != text.count(marker):
            raise Gap("build.gradle.kts: the shortcuts task no longer hardcodes the target package twice")
        changed = True
    if changed and not apply:
        raise Gap("build.gradle.kts needs our package id wiring")
    if changed:
        write(rel, text)
    report("build.gradle.kts", "applied" if changed else "present")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(HERE.parent.parent), help="repository root (default: two levels up)")
    ap.add_argument("--check", action="store_true", help="verify only, never write")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    apply = not args.check
    if not (root / "app").is_dir():
        print(f"not a dsh-go checkout: {root}", file=sys.stderr)
        return 2

    gaps: list[str] = []
    for fn in (
        lambda: step_external_web(root, apply),
        lambda: step_mode_home(root, apply),
        lambda: step_interface_page(root, apply),
        lambda: step_turn_process(root, apply),
        lambda: step_error_text(root, apply),
        lambda: step_error_log(root, apply),
        lambda: step_shortcuts(root, apply),
        lambda: step_gradle(root, apply),
    ):
        try:
            fn()
        except Gap as gap:
            gaps.append(str(gap))
            report("gap", str(gap), fatal=True)
        except (OSError, UnicodeDecodeError) as exc:  # pragma: no cover
            gaps.append(str(exc))
            report("gap", str(exc), fatal=True)

    if gaps:
        print("\nneeds a human, in this order:", file=sys.stderr)
        for i, gap in enumerate(gaps, 1):
            print(f"  {i}. {gap}", file=sys.stderr)
        return 1
    print(f"\nall {len(results)} app-shell changes accounted for", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
