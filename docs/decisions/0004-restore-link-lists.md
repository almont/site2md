# 0004 — Recolocar listas de links em seções que a trafilatura esvaziou

Status: Aceita
Data: 2026-12-23
Complementa: [0003](0003-trafilatura-markdown.md), que continua valendo.

## Contexto
A trafilatura descarta blocos feitos só de links. Na prática, ela mantém o título da seção e remove a lista inteira. Por exemplo, "## Ver também" fica vazio em pt.wikipedia/Star_Wars, e "## See also" também em en.wikipedia/List_of_Star_Wars_films.

Spike (2026-12-23, trafilatura 2.4.0): `favor_recall=True` não muda o resultado nessas páginas.

## Opções
| Critério | A. Pós-processar seções vazias | B. Trocar por markdownify + seletor próprio | C. Só documentar |
|---|---|---|---|
| Recupera as listas | sim, nas seções cujo título foi mantido | sim | não |
| Risco de trazer menus de volta | baixo: só entram seções que a trafilatura aceitou como conteúdo | alto: depende de um seletor próprio | nenhum |
| Código | um módulo pequeno sobre lxml | substitui a extração | nenhum |
| Reversibilidade | alta: um passo opcional | baixa | — |

## Decisão
Opção A, escolhida pelo usuário em 2026-12-23.

Depois da trafilatura, toda seção do Markdown cujo título é seguido direto por outro título, ou pelo fim do texto, é procurada no HTML original, pelo mesmo texto de título. As listas `<ul>`/`<ol>` dessa seção que contenham links entram como itens Markdown com links absolutos. Depois disso, os links passam pela mesma reescrita do resto da página.

Listas que estão dentro de `nav`, `header`, `footer`, `aside`, `role=navigation` ou tabelas são ignoradas.

## Consequências
- (+) "Ver também", "See also" e índices de seção voltam, e os links locais deles são reescritos.
- (−) Uma lista que a trafilatura removeu de propósito, numa seção que ela manteve vazia, também volta. É raro: seção vazia quase sempre significa lista descartada.
- (−) Sumários fora das seções, como o sumário lateral da Wikipédia, continuam de fora. É o comportamento desejado, porque ficam fora do conteúdo principal.

## Reversibilidade
Alta: o passo fica isolado em `convert.py` e pode ser removido sem afetar o resto.

## Fontes
- Spike local com trafilatura 2.4.0 em 2026-12-23 (pt.wikipedia/Star_Wars, en.wikipedia/List_of_Star_Wars_films, python-httpx.org).
