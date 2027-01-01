"""Application Desktop CodeCheck : Salle d'Examen Verrouillee & Cockpit Prof Local (PDF #20).

Encapsule directement le frontend React/Vite existant dans une fenetre native Python (`pywebview`)
sans reecrire l'interface web.

Exemples d'utilisation :
  python desktop/app.py                                     # Ouvre le selecteur de mode
  python desktop/app.py --mode exam                         # Mode Salle d'Examen Verrouillee (plein ecran + Alt+Tab)
  python desktop/app.py --mode cockpit                      # Mode Cockpit Prof Local (Docker, dossiers, exports)
  python desktop/app.py --mode exam --submission <SUB_ID>   # Ouvre directement l'epreuve sur une soumission
"""

from __future__ import annotations

import argparse
import html
import os
import sys
from pathlib import Path

# Permet d'importer `desktop.*` qu'on lance depuis la racine du repo ou depuis `desktop/`
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from desktop.cockpit_bridge import DesktopJSBridge, detect_local_docker_status
from desktop.proctoring import ExamProctoringSession

DEFAULT_API_URL = os.getenv("CODECHECK_API_URL", "http://localhost:8000").rstrip("/")
DEFAULT_WEB_URL = os.getenv("CODECHECK_WEB_URL", "http://localhost:5173").rstrip("/")


def build_launcher_html(api_url: str, web_url: str, docker_status: dict) -> str:
    safe_api_url = html.escape(str(api_url), quote=True)
    safe_web_url = html.escape(str(web_url), quote=True)
    docker_ok = bool(docker_status.get("docker_available"))
    safe_version = html.escape(str(docker_status.get("docker_version") or ""), quote=True)
    safe_error = html.escape(str(docker_status.get("error") or "non démarré"), quote=True)
    docker_badge = (
        f"Docker actif (v{safe_version})"
        if docker_ok
        else f"Docker inactif ({safe_error})"
    )
    images_html = "".join(
        f"<span class='pill {'ok' if isinstance(meta, dict) and meta.get('installed') else 'off'}'>"
        f"{html.escape(str(lang).upper(), quote=True)}</span>"
        for lang, meta in (docker_status.get("images") or {}).items()
    )
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8" />
  <title>CodeCheck Desktop — Salle d'Examen & Cockpit Prof</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
      background: radial-gradient(circle at top, #172554, #090d16 65%); color: #f8fafc;
      min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px;
    }}
    .wrap {{ max-width: 820px; width: 100%; }}
    .eyebrow {{ font-size: 11px; letter-spacing: 0.14em; text-transform: uppercase; color: #60a5fa; font-weight: 700; }}
    h1 {{ margin: 8px 0 6px; font-size: 28px; }}
    .sub {{ color: #94a3b8; margin: 0 0 24px; font-size: 14px; line-height: 1.5; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; }}
    .card {{
      background: rgba(15, 23, 42, 0.88); border: 1px solid rgba(148, 163, 184, 0.2);
      border-radius: 14px; padding: 20px; display: flex; flex-direction: column; justify-content: space-between;
    }}
    .card h2 {{ margin: 0 0 8px; font-size: 18px; }}
    .card p {{ margin: 0 0 14px; color: #cbd5e1; font-size: 13px; line-height: 1.5; }}
    ul {{ margin: 0 0 16px; padding-left: 18px; color: #94a3b8; font-size: 12.5px; line-height: 1.6; }}
    button {{
      width: 100%; padding: 11px 14px; border-radius: 10px; border: none; cursor: pointer;
      font-weight: 700; font-size: 13.5px; transition: transform 0.1s ease;
    }}
    button:active {{ transform: scale(0.98); }}
    .btn-exam {{ background: linear-gradient(135deg, #2563eb, #1d4ed8); color: #fff; }}
    .btn-prof {{ background: linear-gradient(135deg, #059669, #047857); color: #fff; }}
    .status-bar {{
      margin-top: 18px; padding: 12px 16px; border-radius: 10px;
      background: rgba(15, 23, 42, 0.72); border: 1px solid rgba(148, 163, 184, 0.16);
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
      font-size: 12px; color: #cbd5e1;
    }}
    .pill {{
      display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 10.5px; font-weight: 700; margin-right: 4px;
    }}
    .pill.ok {{ background: rgba(34, 197, 94, 0.18); color: #86efac; border: 1px solid rgba(34, 197, 94, 0.4); }}
    .pill.off {{ background: rgba(148, 163, 184, 0.12); color: #94a3b8; border: 1px solid rgba(148, 163, 184, 0.25); }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="eyebrow">CODECHECK DESKTOP · 100 % PYTHON (PYWEBVIEW)</div>
    <h1>Salle d'Examen Verrouillée & Cockpit Prof Local</h1>
    <p class="sub">
      Encapsule directement le frontend React CodeCheck ({safe_web_url}) avec protection plein écran native,
      détection Alt+Tab et outils locaux enseignant (API : {safe_api_url}).
    </p>

    <div class="grid">
      <div class="card">
        <div>
          <h2>🔒 Mode Salle d'Examen Verrouillée</h2>
          <p>Conçu pour les TP notés et examens surveillés façon Safe Exam Browser, sans Copilot ni onglets externes.</p>
          <ul>
            <li>Plein écran obligatoire pendant les questions QLC et le défi</li>
            <li>Détection native OS de sortie de fenêtre et <code>Alt+Tab</code></li>
            <li>Remontée factuelle et neutre dans le rapport enseignant</li>
          </ul>
        </div>
        <button class="btn-exam" onclick="window.pywebview.api.launch_mode('exam', '')">
          Démarrer en Mode Salle d'Examen →
        </button>
      </div>

      <div class="card">
        <div>
          <h2>🧭 Mode Cockpit Prof Local</h2>
          <p>Poste de pilotage local pour gérer vos classes, surveiller Docker et exporter les notes en 1 clic.</p>
          <ul>
            <li>Détection locale du démon Docker et des 6 images sandbox</li>
            <li>Import natif de dossiers hors-ligne (anti-symlink)</li>
            <li>Exports CSV classe & rapports PDF sauvegardés sur disque</li>
          </ul>
        </div>
        <button class="btn-prof" onclick="window.pywebview.api.launch_mode('cockpit', 'enseignant')">
          Ouvrir le Cockpit Prof Local →
        </button>
      </div>
    </div>

    <div class="status-bar">
      <div><strong>Sandbox locale :</strong> {docker_badge}</div>
      <div>{images_html}</div>
    </div>
  </div>
</body>
</html>"""


def _inject_exam_proctoring_js(window: object) -> None:
    """Injecte les ecouteurs visibilitychange / blur / paste > 80 car. / fullscreenchange et auto-sync session."""
    js = r"""
    (function() {
      if (window.__ccDesktopProctoringInjected) return;
      window.__ccDesktopProctoringInjected = true;

      function getPhase() {
        var p = window.location.pathname || '';
        if (p.indexOf('/questions/') === 0) return 'questions';
        if (p.indexOf('/defi/') === 0) return 'challenge';
        return 'general';
      }

      var lastSyncedKey = '';
      function syncExamLockFromRoute() {
        if (!window.pywebview || !window.pywebview.api) return;
        var p = window.location.pathname || '';
        var match = p.match(/^\/(?:questions|defi)\/([^/?#]+)/);
        if (!match) return;
        var subId = decodeURIComponent(match[1]);
        var token = '';
        try {
          token = localStorage.getItem('codecheck_auth_token') || '';
        } catch (e) {
          token = '';
        }
        if (!subId || !token) return;
        var syncKey = subId + '|' + token;
        if (syncKey === lastSyncedKey) return;
        lastSyncedKey = syncKey;
        try {
          window.pywebview.api.enter_exam_lock(subId, token);
        } catch (e) {}
      }

      syncExamLockFromRoute();
      window.addEventListener('popstate', syncExamLockFromRoute);
      if (window.history && typeof window.history.pushState === 'function') {
        var origPushState = window.history.pushState;
        window.history.pushState = function() {
          var ret = origPushState.apply(this, arguments);
          syncExamLockFromRoute();
          return ret;
        };
      }
      if (window.history && typeof window.history.replaceState === 'function') {
        var origReplaceState = window.history.replaceState;
        window.history.replaceState = function() {
          var ret = origReplaceState.apply(this, arguments);
          syncExamLockFromRoute();
          return ret;
        };
      }
      window.setInterval(syncExamLockFromRoute, 1500);

      document.addEventListener('visibilitychange', function() {
        if (!window.pywebview || !window.pywebview.api) return;
        if (document.hidden) {
          window.pywebview.api.report_exam_event('visibility_hidden', getPhase(), 0, 'Onglet ou fenêtre masqué');
        } else {
          window.pywebview.api.report_exam_event('focus_restored', getPhase(), 0, 'Fenêtre visible');
        }
      });
      window.addEventListener('blur', function() {
        if (window.pywebview && window.pywebview.api) {
          window.pywebview.api.report_exam_event('window_blur', getPhase(), 0, 'Perte de focus fenêtre');
        }
      });
      function handleFullscreenChange() {
        if (!window.pywebview || !window.pywebview.api) return;
        if (!document.fullscreenElement && !document.webkitFullscreenElement) {
          window.pywebview.api.report_exam_event('fullscreen_exit', getPhase(), 0, 'Sortie du mode plein écran détectée');
        }
      }
      document.addEventListener('fullscreenchange', handleFullscreenChange);
      document.addEventListener('webkitfullscreenchange', handleFullscreenChange);
      document.addEventListener('paste', function(e) {
        if (!window.pywebview || !window.pywebview.api) return;
        var text = (e.clipboardData && e.clipboardData.getData('text')) || '';
        if (text.length >= 80) {
          window.pywebview.api.report_exam_event('large_paste', getPhase(), text.length, 'Copier-coller massif détecté');
        }
      });
    })();
    """
    try:
        window.evaluate_js(js)  # type: ignore[attr-defined]
    except Exception:
        pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Application Desktop CodeCheck (Salle d'Examen Verrouillée & Cockpit Prof Local)"
    )
    parser.add_argument(
        "--mode",
        choices=["launcher", "exam", "cockpit"],
        default="launcher",
        help="Mode de démarrage : launcher (sélecteur), exam (Salle d'Examen plein écran) ou cockpit (Cockpit Prof).",
    )
    parser.add_argument("--url", default=DEFAULT_WEB_URL, help="URL du frontend React CodeCheck.")
    parser.add_argument("--api", default=DEFAULT_API_URL, help="URL du backend FastAPI CodeCheck.")
    parser.add_argument("--submission", default="", help="ID de soumission à ouvrir directement en mode examen.")
    parser.add_argument("--token", default="", help="JWT d'authentification optionnel pour la télémétrie d'examen.")
    parser.add_argument(
        "--no-fullscreen",
        action="store_true",
        help="Désactive le plein écran automatique (utile pour tests/débogage).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        import webview
    except ImportError:
        print(
            "pywebview n'est pas installé dans cet environnement Python.\n"
            "Installez-le avec : pip install -r desktop/requirements.txt",
            file=sys.stderr,
        )
        return 1

    proctoring = ExamProctoringSession(
        api_base_url=args.api,
        submission_id=args.submission or None,
        auth_token=args.token or None,
        expected_window_title_substr="CodeCheck",
    )
    bridge = DesktopJSBridge(
        mode=args.mode,
        api_base_url=args.api,
        web_base_url=args.url,
        proctoring=proctoring,
        is_fullscreen=(args.mode == "exam" and not args.no_fullscreen),
    )

    if args.mode == "exam":
        target_url = f"{args.url.rstrip('/')}/questions/{args.submission}" if args.submission else args.url
        window = webview.create_window(
            title="CodeCheck — Salle d'Examen Verrouillée",
            url=target_url,
            js_api=bridge,
            fullscreen=(not args.no_fullscreen),
            on_top=True,
            confirm_close=True,
        )
    elif args.mode == "cockpit":
        window = webview.create_window(
            title="CodeCheck — Cockpit Prof Local",
            url=f"{args.url.rstrip('/')}/enseignant",
            js_api=bridge,
            width=1360,
            height=860,
            resizable=True,
        )
    else:
        docker_status = detect_local_docker_status()
        window = webview.create_window(
            title="CodeCheck Desktop — Salle d'Examen & Cockpit Prof",
            html=build_launcher_html(args.api, args.url, docker_status),
            js_api=bridge,
            width=980,
            height=680,
            resizable=True,
        )

    bridge.bind_window(window)

    def _on_loaded() -> None:
        if bridge.mode == "exam":
            _inject_exam_proctoring_js(window)

    def _on_closed() -> None:
        proctoring.stop()

    window.events.loaded += _on_loaded
    window.events.closed += _on_closed

    if args.mode == "exam":
        proctoring.start()

    webview.start(debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
