# Relatório de Filtragem de Metadados

**Data de Execução:** 06/12/2026 13:44:40

## Resumo

- **Total de tabelas originais:** 30
- **Tabelas mantidas:** 30
- **Tabelas removidas:** 0
- **Percentual removido:** 0.00%

## Critério de Filtragem

Foram removidas **apenas** as tabelas com `row_count = 0` (tabelas vazias).

## Tabelas Removidas

Total de tabelas removidas: **0**

| Schema | Nome da Tabela | Row Count |
|--------|----------------|-----------|

## Tabelas Mantidas

Total de tabelas mantidas: **30**

### Estatísticas das Tabelas Mantidas

- **Menor row_count:** 0
- **Maior row_count:** 893,925
- **Média de row_count:** 102,179.90

### Amostra das Tabelas Mantidas (primeiras 20)

| Schema | Nome da Tabela | Row Count |
|--------|----------------|-----------|
| public | account_permission | 7,128 |
| public | broker | 10 |
| public | cash_transaction | 265,030 |
| public | charge | 15 |
| public | commission_rate | 240 |
| public | company | 500 |
| public | company_competitor | 1,500 |
| public | customer | 1,000 |
| public | customer_account | 5,000 |
| public | customer_taxrate | 2,000 |
| public | daily_market | 893,925 |
| public | exchange | 4 |
| public | financial | 10,000 |
| public | holding | 112,708 |
| public | holding_history | 348,721 |
| public | holding_summary | 46,738 |
| public | industry | 102 |
| public | last_trade | 685 |
| public | news_item | 1,000 |
| public | news_xref | 0 |

*... e mais 10 tabelas*

## Justificativa Científica

A remoção de tabelas com `row_count = 0` é justificada pelos seguintes motivos:

1. **Ausência de Dados:** Tabelas vazias não contêm informações que possam contribuir para a análise ou geração de insights pela LLM.

2. **Redução de Ruído:** A inclusão de metadados de tabelas vazias adiciona ruído informacional sem valor semântico ou estatístico.

3. **Otimização de Recursos:** A remoção dessas tabelas reduz o tamanho do payload enviado para a LLM, otimizando o uso de tokens e melhorando a eficiência do processamento.

4. **Foco em Dados Relevantes:** Manter apenas tabelas com dados reais permite que a LLM concentre sua análise em estruturas que efetivamente contêm informação.

---

*Relatório gerado automaticamente pelo script de filtragem de metadados.*
