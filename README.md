# Painel de Status/Ocorrências — API TPL (via GitHub Actions + Pages)

Este repositório contém um painel web que fica **sempre atualizado
sozinho**, sem precisar de nenhum servidor seu:

1. Todo início de hora, o **GitHub Actions** roda `build_dashboard.py`,
   que consulta a API da TPL, compara com o snapshot anterior
   (`data/state.json`) e grava qualquer mudança de status como uma nova
   ocorrência (`data/events.jsonl`).
2. O painel (`docs/index.html`) é regenerado e commitado de volta no
   repositório.
3. O **GitHub Pages** publica esse HTML automaticamente num link
   público (ou privado, se o seu plano permitir Pages privado).

Você não precisa rodar nada localmente depois do setup inicial.

## Setup (uma vez só)

### 1. Criar o repositório

Crie um repositório novo no GitHub (pode ser privado) e suba todos os
arquivos deste pacote para ele (branch `main`):

```bash
cd tpl-dashboard
git init
git add .
git commit -m "Setup inicial do painel TPL"
git branch -M main
git remote add origin https://github.com/SEU-USUARIO/SEU-REPO.git
git push -u origin main
```

### 2. Cadastrar as credenciais como *Secrets*

No repositório: **Settings → Secrets and variables → Actions → New
repository secret**. Crie três secrets:

| Nome         | Valor                          |
|--------------|----------------------------------|
| `TPL_APIKEY` | sua apikey da TPL                |
| `TPL_TOKEN`  | seu token da TPL                 |
| `TPL_EMAIL`  | `igor@denavita.com` (ou o e-mail autorizado) |

Isso mantém as credenciais fora do código — só o workflow consegue lê-las.

### 3. Dar permissão de escrita ao workflow

**Settings → Actions → General → Workflow permissions** → selecione
**"Read and write permissions"** e salve. (Sem isso, o workflow não
consegue commitar `data/` e `docs/` de volta no repo.)

### 4. Ativar o GitHub Pages

**Settings → Pages** → em "Build and deployment", **Source: Deploy
from a branch** → **Branch: `main`**, pasta **`/docs`** → **Save**.

O link do painel vai ficar em algo como:
```
https://SEU-USUARIO.github.io/SEU-REPO/
```
(o próprio GitHub mostra o link exato nessa mesma tela, alguns minutos
depois de salvar).

### 5. Disparar a primeira sincronização

Vá em **Actions → TPL Sync & Dashboard → Run workflow** (botão à
direita) para rodar manualmente pela primeira vez, em vez de esperar a
próxima hora cheia. Depois disso, ele roda sozinho a cada hora (cron
`0 * * * *`, horário UTC).

## Estrutura

```
tpl-dashboard/
├── .github/workflows/sync.yml   # agendamento (a cada hora) + workflow_dispatch manual
├── build_dashboard.py           # busca API, faz diff, grava ocorrências, gera o HTML
├── tpl_client.py                 # cliente da API TPL (auth, ordersbystate, etc.)
├── requirements.txt
├── data/
│   ├── state.json                # snapshot atual de cada pedido (fonte de verdade)
│   └── events.jsonl              # log de ocorrências, uma por linha (append-only)
└── docs/
    └── index.html                 # painel publicado pelo GitHub Pages
```

## Cobertura atual e próximos passos

O painel hoje cobre pedidos **antes da expedição** — estados
`alabel` (aguardando etiqueta), `awms` (aguardando WMS) e `anf`
(aguardando nota), via `get/ordersbystate`. Depois que o pedido sai
(em trânsito, entregue, extraviado etc.), ele some desses filtros.

`tpl_client.py` já tem os métodos `order_status`, `order_detail` e
`tracker` prontos para consultar pedidos já expedidos — é só decidir a
lista de pedidos "em trânsito" (por exemplo, todo pedido que já teve
ocorrência de saída no `events.jsonl` mas ainda não tem ocorrência de
entrega) e adicionar essa consulta em `build_dashboard.py`.

Outra opção, sugerida pela própria TPL, é usar **webhooks**
(`put/triggers`) em vez de polling para os eventos de transporte
(`EM TRANSITO`, `ENTREGUE`, `EXTRAVIO` etc.) — isso exigiria um pequeno
servidor recebendo POSTs, então é um passo além do que o GitHub Actions
sozinho cobre.

## Ajustando a frequência

Para mudar de hora em hora para, por exemplo, a cada 15 minutos, edite
o cron em `.github/workflows/sync.yml`:

```yaml
schedule:
  - cron: "*/15 * * * *"
```

(O menor intervalo confiável em cron do GitHub Actions costuma ser de
alguns minutos; agendamentos muito frequentes podem sofrer atraso pela
própria infraestrutura do GitHub em horários de pico.)
