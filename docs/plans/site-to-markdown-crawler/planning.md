# Planejamento — Crawler local de site para Markdown

Status: **acordado** (pronto para `architecting`)
Data: 2026-12-23

## Problema

O usuário quer uma aplicação que roda localmente: recebe uma URL, descobre todos os hiperlinks do site e converte cada página em um arquivo Markdown, até que todas as páginas alcançáveis tenham sido lidas.

## Contexto do projeto

- Projeto novo (greenfield): pasta `/home/almont/Work/web-scraping` vazia, sem Git, sem código ou manifesto de dependências.

## Decisões do usuário

| # | Tema | Decisão |
|---|------|---------|
| 1 | Escopo do crawl | Seguir apenas links do **mesmo domínio** (host exato da URL inicial, domínio inteiro, independente do subcaminho). Subdomínios e domínios externos não são baixados; permanecem como links absolutos no MD. |
| 2 | JavaScript | **Somente HTML estático** (requisições HTTP simples). Sem navegador headless na v1. |
| 3 | Saída | **Espelhar a estrutura de URLs em pastas** (`saida/<host>/<caminho>.md`; caminhos terminados em `/` viram `index.md`). Links internos reescritos para caminhos relativos aos `.md` locais. Cada arquivo tem cabeçalho com URL de origem e data da captura. |
| 4 | Polidez e limites | Respeitar `robots.txt`; concorrência moderada (padrão ~4) com pequeno atraso; `--max-pages` e `--max-depth` opcionais, **ilimitado por padrão**; recursos não-HTML (PDF, imagens, zip etc.) não são baixados, só mantidos como links. |
| 5 | Interface | **CLI** (ex.: `scrape <url> -o <pasta>`) com progresso visível e **retomada**: reexecutar após interrupção continua de onde parou. |
| 6 | Linguagem | **Python** (restrição registrada; bibliotecas decididas em `architecting`/`refining`). |
| 7 | Conteúdo | **Somente o conteúdo principal** (remove menu, cabeçalho, rodapé, sidebar, banners). Links de navegação continuam sendo usados para descoberta. |

## Escopo

Incluído:
- CLI local que recebe uma URL inicial e pasta de saída.
- Descoberta recursiva (BFS) de links do mesmo host, com normalização e deduplicação de URLs (remover fragmento `#`, resolver relativos, tratar redirecionamentos).
- Conversão do conteúdo principal de cada página HTML para Markdown.
- Reescrita de links internos para os arquivos locais.
- Respeito a `robots.txt`, concorrência/atraso configuráveis, limites opcionais.
- Estado persistido para retomada.
- Relatório final (páginas salvas, ignoradas, com erro).

Excluído (v1):
- Renderização de JavaScript / SPAs.
- Download de imagens, PDFs e outros anexos.
- Subdomínios e domínios externos.
- Interface web/GUI, login/autenticação, formulários.
- Agendamento ou recrawl incremental por mudanças.

## Critérios de aceitação

1. Dado `scrape https://exemplo.com -o saida/`, todas as páginas HTML do host `exemplo.com` alcançáveis por links a partir da URL inicial (e permitidas pelo `robots.txt`) geram um `.md` em `saida/exemplo.com/...`.
2. Nenhuma página é baixada duas vezes (URLs normalizadas; fragmentos ignorados).
3. Links para páginas internas capturadas apontam para o `.md` local correspondente; links externos permanecem absolutos.
4. O MD contém o conteúdo principal, sem menus/rodapés repetidos, e um cabeçalho com URL de origem e data.
5. Páginas de subdomínios, domínios externos e recursos não-HTML não são baixados.
6. Interromper (Ctrl+C) e reexecutar o mesmo comando retoma sem refazer páginas concluídas.
7. `--max-pages` e `--max-depth` limitam o crawl quando informados; sem eles, roda até esgotar a fila.
8. Erros HTTP/timeout de uma página não interrompem o crawl; são registrados no relatório final.
9. Roda inteiramente local, sem serviços externos além do site alvo.

## Premissas

- O site alvo é acessível sem autenticação.
- Query strings distintas são tratadas como páginas distintas, exceto se a refinação definir regras de normalização (ex.: remover parâmetros de rastreamento `utm_*`).
- Redirecionamento para outro host é tratado como externo.
- Atributo `rel=canonical` pode ser usado para deduplicação (decidir em `refining`).

## Riscos e restrições

- **Sites dependentes de JS** produzirão MD vazio/incompleto (aceito na v1; documentar e considerar flag futura).
- **Armadilhas de crawl** (calendários, filtros e paginação infinitos via query string) podem gerar crawl sem fim — mitigar com normalização e limites opcionais.
- **Extração de conteúdo principal** é heurística e pode cortar conteúdo em alguns layouts.
- **Colisões de caminho** (ex.: `/a` e `/a/` ou nomes inválidos no sistema de arquivos) precisam de regra de mapeamento.
- **Bloqueios/rate limit** (429, 503): respeitar `Retry-After` e backoff.
- **Uso ético/legal**: responsabilidade do usuário quanto aos termos dos sites; `robots.txt` respeitado por padrão.

## Atributos de qualidade

- Escala: de dezenas a milhares de páginas por execução.
- Latência: não crítica; prioridade a robustez e polidez sobre velocidade.
- Custo: zero (local).
- Hospedagem: máquina do usuário (Linux confirmado; preferir solução multiplataforma).
- Time: um desenvolvedor; Python.
- Conformidade: respeito a `robots.txt`.

## Questões para as próximas fases

Para `architecting`:
- Modelo de concorrência (asyncio vs threads) e biblioteca HTTP.
- Persistência do estado de retomada (SQLite vs arquivo JSON/JSONL).
- Bibliotecas de extração de conteúdo e conversão HTML→MD.
- Empacotamento/instalação (uv/pipx) e estrutura do projeto.

Para `refining`:
- Regras exatas de normalização de URL e mapeamento URL→caminho de arquivo (colisões, caracteres inválidos, query strings).
- Formato do cabeçalho (front matter YAML?).
- Detecção de não-HTML (extensão vs `Content-Type`).
- User-Agent, valores padrão de concorrência/atraso, política de retry.
- Formato do relatório final e logs.
- Estratégia de testes (servidor HTTP local com site fixture).

## Próxima fase

**`architecting`**, pois é projeto novo e há decisões estruturais em aberto (persistência de estado, concorrência, bibliotecas, empacotamento). Depois, `refining`.
