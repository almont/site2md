# 0003 — Extração de conteúdo principal e MD com trafilatura

Status: Aceita
Data: 2026-12-23

## Contexto
Cada página deve virar MD só com o conteúdo principal, sem menus, cabeçalhos e rodapés, mas mantendo os links para que possam ser reescritos. A descoberta de links usa a página inteira.

## Opções
| Critério | trafilatura 2.4 | lxml/selectolax + markdownify 1.2 | readability-lxml 0.9 + markdownify |
|---|---|---|---|
| Conteúdo principal | heurística madura | regras próprias | boa, manutenção lenta |
| Links no MD | `include_links=True` (não verificado na prática) | controle total | controle total |
| Python 3.15 | sim | sim | não (<3.15) |
| Licença | Apache-2.0 | MIT | Apache/MIT |

## Decisão
- A trafilatura extrai e gera o MD com `output_format="markdown"`, `include_links=True` e `include_tables=True`.
- A descoberta de links é feita separadamente, com lxml no HTML completo.
- A reescrita dos links internos é feita no MD gerado.

## Consequências
- (+) Menos código próprio e boa qualidade de extração.
- (−) A preservação de links na saída MD ainda não foi verificada.
  - Mitigação: o primeiro passo do `implementing` é um spike que confirme isso.
  - Plano B: usar a trafilatura para obter o HTML limpo e converter com markdownify.
- (−) Heurísticas podem cortar conteúdo em alguns layouts.

## Reversibilidade
Baixa a média: a troca fica restrita ao módulo de conversão, mas muda a saída de todos os arquivos.

## Fontes (verificadas em 2026-12-23)
- https://pypi.org/project/trafilatura/ — 2.4.0 (2026-11-23), Apache-2.0, Python >=3.10
- https://github.com/adbar/trafilatura (docs/usage-python.rst): output_format markdown, include_links
- https://pypi.org/project/markdownify/ — 1.2.4 (2026-11-18), MIT
- https://pypi.org/project/readability-lxml/ — 0.9, Python <3.15
- https://pypi.org/project/lxml/ — 6.2.1 (2026-11-29)
