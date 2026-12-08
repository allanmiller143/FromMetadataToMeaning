# Relatório de Anonimização de Metadados

**Data de Execução:** 08/12/2026 02:41:18

## Resumo

- **Total de tabelas processadas:** 30
- **Tabelas com colunas sensíveis:** 21
- **Total de colunas anonimizadas (contando repetições entre tabelas):** 28
- **Padrões de sensibilidade configurados:** 86
- **Detecção automática de chaves naturais (PK/FK não-numéricas):** ativada
- **Colunas anonimizadas por serem chave natural (não pelo nome):** 26

## Como funciona

As colunas cujo **nome** bateu com algum padrão de sensibilidade foram mantidas
na estrutura do JSON (nome, tipo, nullable), porém todos os seus **valores**
(`stats.sample_values`, `stats.frequent_values` e `sample_rows`) foram
substituídos pelo token `<anonimizado>`.

Além dos padrões de nome, colunas que são **Primary Key ou Foreign Key** e têm
tipo **não-numérico** (varchar/text/char, em vez de int/serial/bigint) também
foram anonimizadas automaticamente — isso cobre o caso de sistemas legados
(comum no e-SUS) onde a própria chave primária/estrangeira é um dado como
CPF ou CNS. Chaves numéricas (ids sequenciais) foram mantidas intactas,
pois normalmente não identificam ninguém sozinhas e são necessárias para o
LLM entender os relacionamentos entre as tabelas.

## Chaves Anonimizadas por Serem Não-Numéricas (revise com atenção)

| Tabela | Coluna |
|--------|--------|
| public.account_permission | ap_tax_id |
| public.charge | ch_tt_id |
| public.commission_rate | cr_tt_id |
| public.commission_rate | cr_ex_id |
| public.company | co_in_id |
| public.company_competitor | cp_in_id |
| public.customer_taxrate | cx_tx_id |
| public.daily_market | dm_date |
| public.daily_market | dm_s_symb |
| public.exchange | ex_id |
| public.holding | h_s_symb |
| public.holding_summary | hs_s_symb |
| public.industry | in_id |
| public.industry | in_sc_id |
| public.last_trade | lt_s_symb |
| public.sector | sc_id |
| public.security | s_symb |
| public.security | s_ex_id |
| public.taxrate | tx_id |
| public.trade | t_tt_id |
| public.trade | t_s_symb |
| public.trade_history | th_st_id |
| public.trade_request | tr_tt_id |
| public.trade_request | tr_s_symb |
| public.trade_type | tt_id |
| public.watch_item | wi_s_symb |

## Colunas Sensíveis Detectadas (nomes distintos)

| Nome da Coluna | Nº de tabelas em que apareceu |
|----------------|-------------------------------|
| ap_tax_id | 1 |
| ch_tt_id | 1 |
| cr_tt_id | 1 |
| cr_ex_id | 1 |
| co_in_id | 1 |
| cp_in_id | 1 |
| c_email_1 | 1 |
| c_email_2 | 1 |
| cx_tx_id | 1 |
| dm_date | 1 |
| dm_s_symb | 1 |
| ex_id | 1 |
| h_s_symb | 1 |
| hs_s_symb | 1 |
| in_id | 1 |
| in_sc_id | 1 |
| lt_s_symb | 1 |
| sc_id | 1 |
| s_symb | 1 |
| s_ex_id | 1 |
| tx_id | 1 |
| t_tt_id | 1 |
| t_s_symb | 1 |
| th_st_id | 1 |
| tr_tt_id | 1 |
| tr_s_symb | 1 |
| tt_id | 1 |
| wi_s_symb | 1 |

## Detalhe por Tabela

| Tabela | Colunas Anonimizadas (motivo) |
|--------|-------------------------------|
| public.account_permission | ap_tax_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.broker | - |
| public.cash_transaction | - |
| public.charge | ch_tt_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.commission_rate | cr_tt_id (PK/FK com tipo não-numérico (possível chave natural)), cr_ex_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.company | co_in_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.company_competitor | cp_in_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.customer | c_email_1 (padrão de nome), c_email_2 (padrão de nome) |
| public.customer_account | - |
| public.customer_taxrate | cx_tx_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.daily_market | dm_date (PK/FK com tipo não-numérico (possível chave natural)), dm_s_symb (PK/FK com tipo não-numérico (possível chave natural)) |
| public.exchange | ex_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.financial | - |
| public.holding | h_s_symb (PK/FK com tipo não-numérico (possível chave natural)) |
| public.holding_history | - |
| public.holding_summary | hs_s_symb (PK/FK com tipo não-numérico (possível chave natural)) |
| public.industry | in_id (PK/FK com tipo não-numérico (possível chave natural)), in_sc_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.last_trade | lt_s_symb (PK/FK com tipo não-numérico (possível chave natural)) |
| public.news_item | - |
| public.news_xref | - |
| public.sector | sc_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.security | s_symb (PK/FK com tipo não-numérico (possível chave natural)), s_ex_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.settlement | - |
| public.taxrate | tx_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.trade | t_tt_id (PK/FK com tipo não-numérico (possível chave natural)), t_s_symb (PK/FK com tipo não-numérico (possível chave natural)) |
| public.trade_history | th_st_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.trade_request | tr_tt_id (PK/FK com tipo não-numérico (possível chave natural)), tr_s_symb (PK/FK com tipo não-numérico (possível chave natural)) |
| public.trade_type | tt_id (PK/FK com tipo não-numérico (possível chave natural)) |
| public.watch_item | wi_s_symb (PK/FK com tipo não-numérico (possível chave natural)) |
| public.watch_list | - |


## PII Encontrada DENTRO de Texto Livre / Colunas Não Marcadas pelo Nome (revise com atenção)

Estas colunas **não** bateram com nenhum padrão de nome sensível, mas continham
CPF, CNS ou e-mail *embutidos* no valor (ex.: um atestado em texto corrido, ou
um JSON serializado como string). Apenas o trecho encontrado foi substituído
por `<pii_removido>` — o resto do texto original foi mantido.

**IMPORTANTE:** esta varredura reconhece apenas padrões numéricos
(CPF/CNS) e e-mail. Ela **não** identifica nomes de pessoas dentro de texto
livre, pois não existe um padrão confiável para isso. Se alguma das colunas
abaixo for um campo narrativo (atestado, laudo, observação clínica etc.),
o ideal é adicionar o nome dela em `sensitive_columns.json` para que a
coluna INTEIRA seja anonimizada, em vez de depender só desta rede de segurança.

Total de colunas com PII de conteúdo detectada: **17**

| Tabela | Colunas com PII embutida |
|--------|---------------------------|
| public.account_permission | ap_ca_id |
| public.cash_transaction | ct_t_id |
| public.customer_account | ca_id |
| public.financial | fi_revenue, fi_assets, fi_liability, fi_out_basic, fi_out_dilut |
| public.holding | h_t_id, h_ca_id |
| public.holding_history | hh_h_t_id, hh_t_id |
| public.holding_summary | hs_ca_id |
| public.settlement | se_t_id |
| public.trade | t_id, t_ca_id |
| public.trade_history | th_t_id |


## Justificativa

Dados de saúde (como os do e-SUS) frequentemente contêm identificadores
diretos (CPF, CNS, nome) e quase-identificadores (endereço, data de
nascimento, telefone) que não podem ser enviados a serviços de LLM externos.
Em vez de remover a coluna (o que perde a informação estrutural sobre a
existência do campo, útil para o LLM entender o schema), o valor é
substituído por `<anonimizado>`, preservando a estrutura da tabela sem expor
dado real.

---

*Relatório gerado automaticamente pelo script de anonimização de metadados.*
