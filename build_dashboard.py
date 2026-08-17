#!/usr/bin/env python3
"""
Roda dentro do GitHub Actions (agendado). Busca os pedidos na API da
TPL, compara com o snapshot salvo em data/state.json, grava novas
ocorrências em data/events.jsonl e gera docs/index.html (o painel
publicado via GitHub Pages).

Variáveis de ambiente necessárias (configuradas como Secrets do repo):
    TPL_APIKEY, TPL_TOKEN, TPL_EMAIL

Opcionais:
    TPL_BASE_URL, TPL_HTTP_METHOD, TPL_STATES (padrão: alabel,awms,anf)
"""

import html
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from tpl_client import TPLAPIError, client_from_env

ROOT = Path(__file__).parent
STATE_FILE = ROOT / "data" / "state.json"
EVENTS_FILE = ROOT / "data" / "events.jsonl"
OUTPUT_HTML = ROOT / "docs" / "index.html"

DEFAULT_STATES = ["alabel", "awms", "anf"]
STATE_LABELS = {
    "alabel": "Aguardando etiqueta",
    "awms": "Aguardando WMS",
    "anf": "Aguardando nota fiscal",
}

MAX_EVENTS_SHOWN = 300


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def append_events(events: list) -> None:
    if not events:
        return
    EVENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with EVENTS_FILE.open("a", encoding="utf-8") as f:
        for ev in events:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def load_recent_events(limit: int) -> list:
    if not EVENTS_FILE.exists():
        return []
    lines = EVENTS_FILE.read_text(encoding="utf-8").splitlines()
    recent = lines[-limit:]
    return [json.loads(line) for line in reversed(recent)]


def normalize_order(raw: dict, source_state: str) -> dict:
    status = raw.get("status") or {}
    delivery_to = raw.get("deliveryTo") or {}
    return {
        "id": raw.get("id"),
        "number": raw.get("number"),
        "date": raw.get("date"),
        "delivery_forecast": raw.get("deliveryForecast"),
        "tracker": raw.get("tracker"),
        "shipper": raw.get("shipper"),
        "status_code": status.get("code"),
        "status_name": status.get("name"),
        "status_detail": status.get("detail"),
        "delivery_name": delivery_to.get("name"),
        "source_state": source_state,
        "source_label": STATE_LABELS.get(source_state, source_state),
    }


def sync() -> tuple[dict, list, list]:
    """Retorna (novo_state, lista_de_ordens_atuais, novos_eventos)."""
    client = client_from_env()
    states = [s.strip() for s in os.environ.get("TPL_STATES", ",".join(DEFAULT_STATES)).split(",") if s.strip()]

    prev_state = load_state()
    new_state = dict(prev_state)  # mantém pedidos que saíram da lista (progrediram)
    current_orders = []
    new_events = []
    ts = now_iso()
    errors = []

    for state in states:
        try:
            data = client.orders_by_state(state)
        except TPLAPIError as exc:
            errors.append(f"{state}: {exc}")
            continue

        for raw in (data.get("orders") or []):
            norm = normalize_order(raw, state)
            key = str(norm["id"])
            current_orders.append(norm)

            prev = prev_state.get(key)
            changed = prev is None or (
                prev.get("status_code") != norm["status_code"]
                or prev.get("status_name") != norm["status_name"]
            )
            if changed:
                new_events.append({
                    "recorded_at": ts,
                    "order_id": norm["id"],
                    "order_number": norm["number"],
                    "status_code": norm["status_code"],
                    "status_name": norm["status_name"],
                    "status_detail": norm["status_detail"],
                    "source": state,
                })
            new_state[key] = norm

    return new_state, current_orders, new_events, errors, ts


def render_html(current_orders: list, recent_events: list, last_sync: str, errors: list) -> str:
    def esc(v):
        return html.escape(str(v)) if v is not None else ""

    total = len(current_orders)
    by_state = {}
    for o in current_orders:
        by_state.setdefault(o["source_label"], 0)
        by_state[o["source_label"]] += 1

    kpi_cards = "".join(
        f'<div class="card"><div class="card-value">{count}</div>'
        f'<div class="card-label">{esc(label)}</div></div>'
        for label, count in by_state.items()
    )
    kpi_cards += (
        f'<div class="card total"><div class="card-value">{total}</div>'
        f'<div class="card-label">Total monitorado</div></div>'
    )

    order_rows = "".join(
        f"<tr>"
        f"<td>{esc(o['number'])}</td>"
        f"<td>{esc(o['source_label'])}</td>"
        f"<td>{esc(o['status_name'])}</td>"
        f"<td>{esc(o['status_detail'])}</td>"
        f"<td>{esc(o['delivery_forecast'])}</td>"
        f"<td>{esc(o['tracker'])}</td>"
        f"</tr>"
        for o in sorted(current_orders, key=lambda x: (x["source_label"], str(x["number"])))
    ) or '<tr><td colspan="6" class="empty">Nenhum pedido nos estados monitorados agora.</td></tr>'

    event_rows = "".join(
        f"<tr>"
        f"<td>{esc(ev['recorded_at'])}</td>"
        f"<td>{esc(ev['order_number'])}</td>"
        f"<td>{esc(ev['status_name'])}</td>"
        f"<td>{esc(ev['status_detail'])}</td>"
        f"<td>{esc(ev['source'])}</td>"
        f"</tr>"
        for ev in recent_events
    ) or '<tr><td colspan="5" class="empty">Nenhuma ocorrência registrada ainda.</td></tr>'

    error_banner = ""
    if errors:
        items = "".join(f"<li>{esc(e)}</li>" for e in errors)
        error_banner = f'<div class="banner error"><strong>Atenção:</strong><ul>{items}</ul></div>'

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>TPL — Status e Ocorrências de Pedidos</title>
<style>
  :root {{
    --bg: #0f1115; --panel: #171a21; --border: #262b36;
    --text: #e6e8ec; --muted: #9aa3b2; --accent: #5b9bd5;
    --good: #4caf80; --warn: #e0a63e; --bad: #e05b5b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 24px; background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }}
  h1 {{ font-size: 1.4rem; margin: 0 0 4px; }}
  .subtitle {{ color: var(--muted); font-size: 0.85rem; margin-bottom: 20px; }}
  .cards {{ display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 28px; }}
  .card {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    padding: 14px 18px; min-width: 140px;
  }}
  .card.total {{ border-color: var(--accent); }}
  .card-value {{ font-size: 1.6rem; font-weight: 600; }}
  .card-label {{ color: var(--muted); font-size: 0.8rem; margin-top: 2px; }}
  section {{ margin-bottom: 32px; }}
  section h2 {{ font-size: 1.05rem; margin-bottom: 10px; }}
  input[type="search"] {{
    background: var(--panel); border: 1px solid var(--border); color: var(--text);
    padding: 8px 12px; border-radius: 8px; width: 260px; margin-bottom: 10px; font-size: 0.85rem;
  }}
  table {{ width: 100%; border-collapse: collapse; background: var(--panel);
    border: 1px solid var(--border); border-radius: 10px; overflow: hidden; font-size: 0.85rem; }}
  th, td {{ text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-weight: 500; text-transform: uppercase; font-size: 0.72rem;
    letter-spacing: 0.04em; }}
  tr:last-child td {{ border-bottom: none; }}
  .empty {{ color: var(--muted); text-align: center; padding: 18px; }}
  .banner {{ padding: 12px 16px; border-radius: 8px; margin-bottom: 16px; font-size: 0.85rem; }}
  .banner.error {{ background: rgba(224,91,91,0.15); border: 1px solid var(--bad); color: #f0b8b8; }}
  footer {{ color: var(--muted); font-size: 0.75rem; margin-top: 24px; }}
</style>
</head>
<body>
  <h1>Status e Ocorrências de Pedidos — TPL</h1>
  <div class="subtitle">Última sincronização: {esc(last_sync)} (UTC) · atualiza automaticamente a cada hora</div>
  {error_banner}

  <div class="cards">{kpi_cards}</div>

  <section>
    <h2>Pedidos monitorados agora (pré-expedição)</h2>
    <input type="search" id="filter-orders" placeholder="Filtrar por número, status...">
    <table id="orders-table">
      <thead><tr><th>Pedido</th><th>Fase</th><th>Status</th><th>Detalhe</th><th>Previsão</th><th>Rastreio</th></tr></thead>
      <tbody>{order_rows}</tbody>
    </table>
  </section>

  <section>
    <h2>Ocorrências recentes (últimas {len(recent_events)})</h2>
    <input type="search" id="filter-events" placeholder="Filtrar por número, status...">
    <table id="events-table">
      <thead><tr><th>Quando (UTC)</th><th>Pedido</th><th>Status</th><th>Detalhe</th><th>Origem</th></tr></thead>
      <tbody>{event_rows}</tbody>
    </table>
  </section>

  <footer>
    Cobertura atual: pedidos aguardando etiqueta, WMS ou nota fiscal (get/ordersbystate).
    Pedidos já expedidos (em trânsito, entregue etc.) ainda não estão neste painel — ver README do repositório.
  </footer>

<script>
function wireFilter(inputId, tableId) {{
  const input = document.getElementById(inputId);
  const table = document.getElementById(tableId);
  input.addEventListener('input', () => {{
    const q = input.value.toLowerCase();
    table.querySelectorAll('tbody tr').forEach(row => {{
      row.style.display = row.textContent.toLowerCase().includes(q) ? '' : 'none';
    }});
  }});
}}
wireFilter('filter-orders', 'orders-table');
wireFilter('filter-events', 'events-table');
</script>
</body>
</html>
"""


def main():
    new_state, current_orders, new_events, errors, ts = sync()
    save_state(new_state)
    append_events(new_events)
    recent_events = load_recent_events(MAX_EVENTS_SHOWN)

    OUTPUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_HTML.write_text(
        render_html(current_orders, recent_events, ts, errors), encoding="utf-8"
    )

    print(f"Sync concluído em {ts}: {len(current_orders)} pedido(s) atuais, "
          f"{len(new_events)} nova(s) ocorrência(s), {len(errors)} erro(s).")
    if errors:
        for e in errors:
            print("ERRO:", e)


if __name__ == "__main__":
    main()
