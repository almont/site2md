# Arquitetura — Crawler local de site para Markdown

Status: **aceita** (sem decisões materiais em aberto)
Data: 2026-12-23
Plano: [planning.md](plans/site-to-markdown-crawler/planning.md)

## Atributos de qualidade

- Escala: dezenas a milhares de páginas por execução.
- Latência: não crítica; robustez e polidez acima de velocidade.
- Custo: zero; roda localmente.
- Hospedagem: máquina do usuário (Linux confirmado; manter multiplataforma).
- Equipe: um desenvolvedor, Python.
- Conformidade: respeito a `robots.txt`.

## Contexto (C4 nível 1)

```mermaid
flowchart LR
  user([Usuário]) -->|"scrape URL -o pasta"| app[Crawler CLI]
  app -->|HTTP GET HTML + robots.txt| site[(Site alvo<br/>mesmo host)]
  app -->|grava .md + estado| fs[(Sistema de arquivos local)]
```

## Contêineres e componentes (C4 nível 2)

Aplicação única: um processo Python, sem servidores.

```mermaid
flowchart TB
  cli[CLI<br/>click + rich] --> crawler[Orquestrador asyncio<br/>workers + semáforo + atraso]
  crawler --> robots[Robots<br/>protego]
  crawler --> fetch[Fetcher<br/>httpx.AsyncClient]
  crawler --> state[(Estado<br/>SQLite .crawl-state.db)]
  fetch --> links[Descoberta de links<br/>lxml no HTML completo]
  fetch --> extract[Extração + MD<br/>trafilatura]
  extract --> rewrite[Reescrita de links<br/>URL → .md relativo]
  links --> state
  rewrite --> writer[Writer<br/>pasta/host/caminho.md]
```

Fluxo: o orquestrador tira uma URL pendente do SQLite, checa o robots e baixa a página. Os links do HTML completo vão para a fila, deduplicados. O conteúdo principal vira MD, os links internos são reescritos, o arquivo é gravado e a URL é marcada como concluída.

## Decisões

| ADR | Decisão | Status |
|-----|---------|--------|
| [0001](decisions/0001-asyncio-httpx.md) | Concorrência com asyncio + httpx | Aceita |
| [0002](decisions/0002-sqlite-crawl-state.md) | Estado de retomada em SQLite | Aceita |
| [0003](decisions/0003-trafilatura-markdown.md) | Extração e MD com trafilatura | Aceita |
| [0004](decisions/0004-restore-link-lists.md) | Recolocar listas de links em seções vazias | Aceita |

## Convenções (fáceis de reverter, aprovadas)

- Python **3.15** como alvo e mínimo 3.12 (fonte: endoflife.date, 2026-12-23).
- **uv** para ambiente, dependências e lockfile; versões fixadas no lock.
- Layout `src/` com o pacote único e o comando `scrape` exposto via `[project.scripts]`.
- **pytest** com suporte a testes async; testes HTTP com `httpx.MockTransport`, sem rede.
- **ruff** para lint e formatação.
- CLI com **click 8.5** e progresso com **rich 15** (o typer foi descartado por estar em 0.x).
- `robots.txt` lido com **protego 0.7**, porque o `urllib.robotparser` não suporta curingas. O arquivo é baixado pelo próprio httpx.
- CI no GitHub Actions rodando ruff e pytest.
