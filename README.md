# Importação de Pagamentos — ERP UAU (v2)

Ferramenta para gerar a planilha **IMPORTAÇÃO** (pagamentos líquidos dos colaboradores) a partir dos arquivos mensais da contabilidade, cruzando com o DE/PARA e os cadastros do ERP UAU.

Esta versão foi construída do zero a partir do documento *Instruções Iniciais*. Não reutiliza o código da pasta `04 - Sistema`.

---

## 1. Como executar

**Windows (recomendado):** dê dois cliques em `INICIAR_SISTEMA.bat`. O script instala as dependências se necessário, inicia o servidor e abre o navegador em `http://127.0.0.1:8050`.

**Manual:**
```bash
python -m pip install -r requirements.txt
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8050
```

O banco SQLite é criado automaticamente em `data/importacao_v2.sqlite3`. Para usar outra pasta, defina a variável `IMPORTACAO_DATA_DIR`.

---

## 2. Fluxo de uso

**Menu:** Inserção de Arquivos · Preenchimentos (Empresa, Obra, Cargo, Colaboradores, Guias de encargos) · Importação (IMPORTAÇÃO e IMPORTAÇÃO ENCARGOS) · Validações · Histórico · Parâmetros. A aba **Validações** lista tudo o que falta (tela, o que falta, o que fazer) com atalho para o ajuste. Endereços antigos (`#/tabelas`, `#/planilha`, `#/encargos`, `#/configuracoes`) redirecionam para o menu novo. A antiga aba "Informações ERP" foi retirada.

As abas seguem a ordem do trabalho:

1. **Inserção de Arquivos**: envie os arquivos mensais da contabilidade — pode enviar vários de cada tipo de uma vez (ex.: um Empregados e um Relatório de Líquidos por empresa). Os relatórios precisam ser da mesma competência e do mesmo cálculo; misturas são recusadas.
   - **Consignado**: no campo "Consignado (PDF)" envie o Demonstrativo da guia de consignado, **no lugar** do Relatório de Líquidos (os dois juntos são recusados). O sistema lê CPF e valor de cada contrato e **soma por CPF** (confere a soma com o "Total Consignado" do PDF). O lote já fica como **Consignado**: ITEMPROCESSO `IS03041`, CODIGOFORNECEDOR `441` e NOMINALCHEQUE `CAIXA ECONOMICA FEDERAL`; empresa, obra, vínculo e item vêm do CPF como no salário. Sem arquivo de Empregados, usa o do último envio. Não há quebra de estagiário nem ITEMPROCESSO por colaborador. Requer a biblioteca `pypdf` (instalada pelo `INICIAR_SISTEMA.bat`).
   - **Extração**: o arquivo gerado leva só as linhas 100% OK da gravação, numeradas de novo de 1 a N.
   - **Topo da IMPORTAÇÃO**: escolha (obrigatório) o que está sendo importado — **Pagamento de Salários** (ITEMPROCESSO IS00152), **Pagamento de Adiantamento** (IS00153) ou **13º Salário** (IS01708) — e informe vencimento, mês de referência e observação. Cada alteração é salva na hora. Se a escolha divergir do cálculo do Relatório de Líquidos, há pendência impeditiva. A quebra de estagiário (bolsa + VT) vale só para salários. O MESPL fica em Configurações.
   - **Gravar e Histórico**: o botão **Gravar** guarda uma foto da importação no **Histórico** (uma por tipo + competência; gravar de novo substitui). Pode gravar parcial (com linhas a completar), marcado como "Parcial" no Histórico. A **Extração** sai sempre da gravação. A aba Histórico separa Salários, Adiantamentos e Encargos.
2. **Preenchimentos**: um quadro por empresa UAU com a **Base de rateio** (só gravações de salários que têm salários daquela empresa) e o valor de cada guia. Tudo é salvo de uma vez em "Salvar guias". Empresa com guia exige base.
   - Na IMPORTAÇÃO, os dados do lançamento (tipo, vencimento, mês de referência, observação) só são salvos no botão **Gravar dados**; vencimento não pode ser anterior a hoje e datas com ano inválido são recusadas.
   - **Histórico**: cada gravação tem **Resumo** (valor, pessoas, linhas, empresas, obras e rankings por empresa, obra, cargo e tipo), **Ver linhas**, **Extração** e **Excluir** (exclusão também tira a gravação das bases de rateio).
3. **IMPORTAÇÃO**: uma linha por valor a pagar (maior que zero) do Relatório de Líquidos, no formato exato do módulo de customização. Cada linha é preenchida com tudo o que já é possível (contabilidade, DE/PARA, classificação, UAU e Preenchimentos); as células que faltam ficam em destaque e geram pendência. Quando todas as linhas estiverem completas e sem erro impeditivo, o botão **Extração** gera o arquivo `IMPORTACAO.xlsx`.
4. **Tabelas**: DE/PARA da contabilidade para o ERP UAU, preenchido nesta ordem:
   - **Empresa**: cada empresa que aparece nos arquivos da contabilidade (a lista cresce a cada importação) recebe o número de uma empresa **ativa na UAU** (lista da API). O nome da empresa na UAU é preenchido automaticamente pelo número.
   - **Obra**: cada "Cód. empresa contabilidade – Centro de custo" ligado a uma obra **ativa na UAU cadastrada na empresa** definida na aba Empresa (a API devolve as obras de todas as empresas; o sistema filtra por `Empresa_obr`).
   - **Cargo** (vínculo de planejamento): só aceita insumos que existem no planejamento da empresa + obra na UAU. O sistema lê produto e contrato da obra em `Planejamento/ConsultarServicoPlanejamentoPorObra` e os insumos em `Planejamento/ConsultarSaldoSIPlanejada`, somente para a obra da linha clicada (cache de 30 minutos). Com o vínculo escolhido, a tabela mostra descrição do vínculo, item, serviço, descrição do serviço e o saldo (`TotalDisponivelMes`) do mês de planejamento definido em Preenchimentos.
   - **Gravação**: em todas as subabas os campos ficam sempre editáveis e as alterações são um rascunho até o botão **Gravar** da barra no topo (ou **Descartar**). "Limpar" esvazia o campo e o vínculo é apagado ao gravar. Trocar de aba/tela ou fechar o navegador com alterações não gravadas pede confirmação.
   - **Campos com sugestões** (empresa, obra, vínculo, item): busca pelo código ou pelo nome; depois de escolher, o campo mostra só o código e a descrição fica na coluna ao lado.
   - **Colaboradores**: cada pessoa do último arquivo de Empregados com empresa, obra e vínculo da UAU (pelo DE/PARA). Quando o vínculo tem um único item na obra, a classificação é automática; com vários itens, o usuário escolhe pela descrição do serviço. A classificação fica salva por CPF (`colaborador_classificacao`) e vale nas próximas importações enquanto empresa, obra e vínculo forem os mesmos; se mudarem, a linha pede reclassificação. Na IMPORTAÇÃO, a classificação define ITEMPL, SERVICO, PRODUTO e CONTRATO (sem depender da planilha de composições).
   - **Obra › Produto**: produto (e contrato, quando diferente de 1) do planejamento da obra na UAU, da mesma consulta.
   - **Cargo**: cada combinação "Empresa – Obra – Cargo" da contabilidade recebe o código de vínculo de planejamento (e o item, quando o vínculo tiver vários itens na obra). Fica bloqueado até a obra estar definida.
   - O servidor recusa empresa ou obra que não esteja ativa na UAU. O botão de importar a planilha DE/PARA foi retirado da tela; o DE/PARA é preenchido nas subabas.
   - As tabelas de Preenchimentos terminam no fim da janela, para a barra de rolagem lateral ficar sempre visível; a de Cargo quebra as quatro primeiras colunas para caber sem rolagem lateral.
5. **IMPORTAÇÃO ENCARGOS**: em Preenchimentos › Passo 3, o usuário escolhe (obrigatório) o mês de **salários gravado no Histórico** que servirá de peso e informa o valor de cada guia (INSS, FGTS, IRRF, Seguro de Vida, SINTRACON, SECONCI) por empresa UAU e salva todas de uma vez. Cada guia é rateada pelos salários da empresa na IMPORTAÇÃO do mês, por destino de planejamento (obra, produto, contrato, item, vínculo e serviço); a soma das linhas fecha a guia no centavo. Estagiários (bolsa e VT) ficam fora da base do rateio. Fornecedor, código do fornecedor e ITEMPROCESSO de cada encargo estão em `config.py` (`ENCARGOS`). Extração em `IMPORTACAO_ENCARGOS.xlsx`.
6. **Configurações**: lista de tipos de lançamento (ITEMPROCESSO).

Os DE/PARA são preenchidos pelo próprio usuário da importação, a partir dos valores que a contabilidade enviou. Não é preciso digitar nomes de empresas, obras ou cargos.

---

## 3. Regras implementadas

| Coluna da IMPORTAÇÃO | Origem |
|---|---|
| NUMERO | Sequencial 1..N, uma linha por valor a pagar |
| EMPRESA | DE/PARA (Tabelas › Empresa e Obra) |
| OBRA | DE/PARA de obras (empresa contábil + centro de custo → obra UAU) |
| CODIGOFORNECEDOR / NOMINALCHEQUE | UAU (API `Pessoas/ConsultarPessoasPorCondicao`), pelo CPF — só os CPFs do líquido, cache de 30 min |
| VENCIMENTO | Preenchimento básico |
| ITEMPROCESSO | Tipo de lançamento escolhido |
| VALOR | Relatório de Líquidos, pelo CPF |
| ITEMPL | Classificação do colaborador no planejamento da UAU (Tabelas › Colaboradores) |
| MESPL | Preenchimento básico (padrão 01/12/2026) |
| PRODUTO / CONTRATO | Classificação do colaborador (produto e contrato do planejamento da obra na UAU) |
| INSUMO | DE/PARA de cargos: **empresa ERP + cargo + obra** → vínculo PL |
| SERVICO | Classificação do colaborador (serviço do item) |
| OBSERVPAGAMENTO | Preenchimento básico |
| GERARDOCFISCAL | Fixo em 1 |
| ESPECIEDOC | Fixo em `ou` (ver pendências de decisão) |
| DTDOCFISCAL | Último dia do mês de referência |
| COMENTARIOPUBLICO | Observação + " - " + nome da obra no ERP |
| TIPOEMISSAO | `Débito Eletrônico` quando a coluna "Nome Banco" do Empregados contém ITAU (sem diferenciar maiúscula/acento; vale para salários, adiantamento, 13º e benefício admissional — estagiário nas duas linhas). Consignado e encargos: em branco. Gravações anteriores a 27/10/2026 têm `Débito C/C` e continuam valendo |

Demais colunas do modelo são mantidas, na mesma ordem, e ficam vazias.

**Datas na Extração:** VENCIMENTO, MESPL e DTDOCFISCAL saem como data com o formato embutido do Excel nº 14 (data abreviada), igual à Planilha de Importação modelo. Com formato personalizado a customização do UAU recusa ("não está no padrão 'DD/MM/YYYY'").

**Rota atual — "Somente GerarProcesso" (decisão do usuário, 23/10/2026):** uma chamada ao `GerarProcesso` por linha, com o corpo no **modelo ProcessoPagamento** indicado pelo usuário (`montar_processo_modelo`): parcela com NumeroDocumentofiscal (aleatório 1–99 que o colaborador ainda não tem, ou o "Nº do doc. fiscal (teste)" de Parâmetros), DataDocumentoFiscal = DTDOCFISCAL, DocumentoFiscalEntregue = 1, ValorTotalDocumentoFiscal, Provisionado = 1, ObservacaoPagamento, Nominal, ObraFiscal; Itens com VinculosPL — mais os obrigatórios do envio (TipoItem, ControlarEstoque, AcompanhaEntrega, VinculoPL). Nenhuma outra API de escrita: se o UAU recusar, a linha mostra a resposta; se criar, registra o processo e o Doc. fiscal devolvido pelo UAU. "Ver envio" mostra o corpo completo do GravarProcessoRequest (preenchido + null) e os números de documento que o colaborador já tem. Leituras usadas: CAP (InsumosGeral) e números de documento (NotasFiscais/ConsultarNFEntrada).

**Caminho A (alternativa em Parâmetros):** GerarProcesso cria o processo direto no contas a pagar → GerarNotaFiscal cria o Doc. fiscal novo (OU, R/O, tipo 1, data = DTDOCFISCAL, número aleatório 1–99 que o colaborador ainda não tem) → ManutencaoProcesso grava observação e Operação 1. Sem ação humana. Pré-requisito no UAU: **aplicação fiscal padrão no cadastro da empresa** (ou no insumo) — só a validação do GerarNotaFiscal pede; o documento que a customização cria não usa aplicação (`NumeroApi = 0` no item). O documento não vai na parcela do GerarProcesso (lá o UAU só vincula documento já existente).

**Rota XML = mesma da customização (confirmado em 10/2026):** a `IntegrarProcessoPagamentoUAUWS` só grava nas tabelas de integração (status 0 - Criado). O processo e o documento fiscal são gerados quando o **lote é confirmado** no UAU em *Customização › Integrações › Integração Processos Pagamento* (ou pelo agendamento do ProUau). O sistema manda todas as linhas de um envio no mesmo lote (LoteRegistrosProc numérico MMDDHHMMSS), deixa as linhas "Aguardando confirmação no UAU" e, no "Conferir no UAU", localiza os processos criados depois da confirmação (mesma empresa/obra, fornecedor, item, valor e observação) e registra número e Doc. fiscal.

**Gerar Processos — rota usada (decisão de 10/2026):** o envio usa o `ProcessoPagamento/GerarProcesso` (descrito abaixo), com o documento fiscal na parcela com número aleatório de 1 a 99 que o fornecedor ainda não tem na empresa (consulta `NotasFiscais/ConsultarNFEntrada` + números sorteados no mesmo envio): o mesmo documento nunca vai para dois processos do mesmo fornecedor; entre fornecedores diferentes o número pode repetir. O GerarProcesso só vincula documento já existente; documento novo depende do `GerarNotaFiscal` (aplicação fiscal configurada no UAU) e do botão Completar. Parâmetros › Gerar processos no UAU › **Rota de envio** permite trocar para a integração por XML da `ProcessoPagamento/IntegrarProcessoPagamentoUAUWS` (`montar_xml`, LoteRegistrosProc numérico); o GerarProcesso continua o padrão. Ponto estável do código em `_versoes/2026-10-23 - GerarProcesso (estavel)` (com STATUS.md). Sobre a integração por XML (XSD `ProcPagamentoXSD`), que é o mesmo mecanismo da customização/planilha. Cada linha vira um XML com os campos da planilha (`GerarDocFiscalProc` = GERARDOCFISCAL, `dtDocFiscalProc` = DTDOCFISCAL, `EspecieDocproc` = ESPECIEDOC, `ChqNomeProc` = NOMINALCHEQUE, `ObsPagProc` = OBSERVPAGAMENTO, `ProvParcProc` = 1, `TipoChqProc` = TIPOEMISSAO, `ComentarioProcPar` = COMENTARIOPUBLICO, item e vínculo PL); empresa pagadora/faturada não vão (ficam em branco). O UAU gera o documento fiscal sozinho, sem exigir aplicação fiscal. A rota não devolve o número do processo: o sistema o localiza no UAU (processo de hoje na empresa/obra, mesmo fornecedor, item, valor e observação); se não achar, a linha fica "Conferir no UAU" para o usuário informar o número. O GerarProcesso/GerarNotaFiscal (descrito abaixo) ficou só para completar processos antigos.

**Gerar Processos (UAU):** ao lado da Extração (IMPORTAÇÃO e Histórico), abre a tela da gravação com uma linha por lançamento 100% OK. Cada linha vira um processo de pagamento via `ProcessoPagamento/GerarProcesso` (tipo 1, TipoItem 0 = insumo geral: o item é o ITEMPROCESSO/IS e o VinculoPL liga ao INSUMO/IP do planejamento, como nos processos de salário já existentes no UAU): Empresa, Obra, CodigoFornecedor; uma parcela com VENCIMENTO e VALOR (e o TipoEmissao do Itaú quando TIPOEMISSAO = Débito C/C); um item ITEMPROCESSO, quantidade 1 × VALOR, com o vínculo PL (ITEMPL, PRODUTO, CONTRATO, SERVICO, INSUMO, MESPL). O usuário confirma **linha a linha** (botão Gerar/Reenviar) ou o **lote completo**. O envio roda em segundo plano, 4 linhas ao mesmo tempo (`PROCESSOS_EM_PARALELO`), e o resultado de cada linha (nº do processo ou mensagem do UAU) fica em `processos_uau`: linha gerada nunca é reenviada; o lote completo envia só as pendentes e as com erro. Encargos também sobem, um processo por linha de rateio (o time junta no ERP). Se o sistema cair durante uma chamada, a linha fica "Conferir no UAU" até o usuário informar o número ou confirmar que não foi criado. Gravação com processo gerado não pode ser substituída nem excluída. **Processo excluído no UAU:** ao abrir a tela (e no botão "Conferir no UAU", e antes de bloquear substituição/exclusão da gravação) o sistema confere pela `ProcessoPagamento/ConsultarProcessos` (só leitura) se cada processo gerado ainda existe; o que não existe mais volta a "Pendente" com a observação "Processo nº X não existe mais no UAU (excluído)" e pode ser enviado de novo. Sem conexão com a UAU, vale o registro (bloqueia). "Ver envio" mostra o corpo que seria enviado. Unidade do item sempre `VB` (verba). CAP do item: lido do cadastro do insumo na UAU (`InsumosGeral/ConsultarInsumosGeral`, campo `Cap_ins`, com patrimônio/item de manutenção = 2 "não filtrar"; cache de 30 min); item sem CAP no cadastro bloqueia o envio antes de chamar o GerarProcesso. Parâmetros › Gerar processos no UAU: tipo de emissão do Itaú (padrão "Débito C/C", como o UAU grava) e a trava **Envio ao UAU liberado** (desligada por padrão). O documento fiscal vai **junto com o processo**, na parcela (`Parcelas[].DocumentoFiscal`: NumeroNota = maior número OU/R-O que o fornecedor já tem na empresa + 1, como a customização — consultado em `NotasFiscais/ConsultarNFEntrada`; nunca um número existente, porque o UAU vincularia o documento antigo de outro mês —, SerieNota R/O, EspecieNota OU, TipoNota 1, NFEletronica 0), como na customização; depois de criar, o sistema lê o processo no UAU para confirmar o "Doc. fiscal". Se o UAU recusar o documento nessa chamada (HTTP 400, processo não criado), manda o processo de novo sem ele e usa o `GerarNotaFiscal` (que exige aplicação fiscal no cadastro do insumo ou da empresa). Depois do GerarProcesso, cada processo é completado como a customização faz: **documento fiscal** se ainda faltar (`GerarNotaFiscal`: espécie OU, série R/O, tipo 1, não eletrônica, emissão e entrada = DTDOCFISCAL, número aleatório de 1 a 99 sem repetir por fornecedor no envio — preenche NumeroDocumentofiscal, DataDocumentoFiscal e ValorTotalDocumentoFiscal = valor do processo) e **observação/Operação** (`ManutencaoProcesso`: ObservacaoPagamento = OBSERVPAGAMENTO e Provisionado = 1 - Provisionado; o GerarProcesso grava 2 - Adiantamento). Empresa pagadora/faturada: nenhuma rota da API tem esses campos; o UAU preenche sozinho nos processos do usuário de integração (PORTAL) — ajuste na configuração do UAU. Se uma dessas etapas falhar, o processo fica "Gerado · incompleto" e o botão Completar faz só o que falta (antes lê o processo no UAU, para não duplicar o documento). Não são enviados NOMINALCHEQUE e COMENTARIOPUBLICO (o time completa no UAU). É a única escrita do sistema no UAU (`uau.gerar_processo`); as demais rotas seguem bloqueadas.

**Arquivo de Empregados:** aceita o layout novo ("Descrição cargo", "Nome", "Nome Banco") e o antigo ("Nome cargo", "Nome do Empregado", "Razão Emp"), em `.xlsx` ou `.xls`. O `.xls` exportado pela folha não segue o formato padrão: quando a biblioteca `xlrd` recusa, o sistema converte com o Excel instalado (pywin32), o que leva alguns segundos. O layout novo não traz a razão social da empresa: os nomes já gravados são mantidos e uma empresa nova aparece só com o código.

**Regras de segurança**
- Nenhum código é presumido. Se algo não puder ser identificado, a célula fica vazia, em destaque, e vira pendência — a linha continua na planilha.
- Valores zero ou negativos não entram na planilha (o ERP não aceita zeros).
- **Estagiários** (cargo com palavra iniciada em ESTAGIARI: ESTAGIÁRIO, ESTAGIÁRIA, ESTAGIÁRIO(A) e variações): o líquido vira duas linhas — bolsa auxílio = líquido − VT (ITEMPROCESSO `IS01345`) e vale-transporte = VT (`IS00179`). Valor do VT (padrão R$ 465,00) e códigos em Configurações. Líquido menor ou igual ao VT gera pendência impeditiva.
- **ITEMPROCESSO por colaborador** (Parâmetros): CPFs listados usam o código informado no lugar do código do tipo de importação, em qualquer tipo, e não passam pela quebra de estagiário. Os CPFs e códigos ficam gravados no banco (o código não traz CPF nenhum).
- **100% OK**: linha completa e sem pendência impeditiva do colaborador. A IMPORTAÇÃO tem filtro para mostrar só esses processos ou só os a completar.
- Um cargo **nunca** é associado a um vínculo só pelo nome: sempre com empresa e obra.
- Quando um vínculo tem mais de um item de planejamento na obra, o item é escolhido por colaborador (Tabelas › Colaboradores). Com um item só, a classificação é automática.
- A planilha só é extraída quando todas as linhas estão completas e não há pendências impeditivas (nível *erro*). Avisos não bloqueiam.

---

## 4. Pendências

| Código | Nível | Significado |
|---|---|---|
| UAU_PESSOAS_INDISPONIVEL | erro | UAU não respondeu: fornecedor (código e nome) fica vazio em todas as linhas |
| DEPARA_EMPRESA | erro | Empresa contábil sem empresa UAU (Tabelas › Empresa) |
| DEPARA_OBRA | erro | Centro de custo sem obra no DE/PARA (Tabelas › Obra) |
| DEPARA_CARGO | erro | Cargo sem vínculo de planejamento para empresa + obra (Tabelas › Cargo) |
| ITEM_NAO_DEFINIDO | erro | Colaborador sem item de planejamento (Tabelas › Colaboradores) |
| SEM_CONTABIL | erro | CPF do líquido não está no arquivo de Empregados (e não tem empresa/obra/vínculo definidos em Colaboradores) |
| AVULSO_INCOMPLETO | erro | Colaborador fora do Empregados sem empresa, obra ou vínculo definido em Colaboradores |
| ENCARGO_SEM_VINCULO | erro | Obra (ou composição, nas obras DHOH/JDHO/DHO) sem o vínculo do encargo (IP00641/IP00642) no planejamento |
| BENEFICIO_DESTINO | erro | Empresa/obra da planilha de benefícios sem empresa e obra do UAU (Preenchimentos › Benefícios) |
| BENEFICIO_VINCULO | erro | Obra sem vínculo de benefícios definido no planejamento (Preenchimentos › Benefícios) |
| BANCO_CONTA_EMPRESA | aviso | Empresa UAU sem banco/conta em Parâmetros (BANCO e CONTA ficam em branco; não trava) |
| SEM_CADASTRO_ERP | erro | CPF sem cadastro de pessoa na UAU |
| CPF_CONFLITO_ERP | erro | CPF com mais de um código de pessoa na UAU |
| LIQUIDO_DUPLICADO | erro | CPF repetido no Relatório de Líquidos |
| PREENCHIMENTO_* | erro | Preenchimento básico obrigatório ausente |
| VALOR_ZERO | aviso | Valor zero, não importado |
| CENTRO_CUSTO_DIVERGENTE | aviso | Centro de custo do líquido diferente do arquivo de Empregados (usa o de Empregados) |
| SEM_LIQUIDO | aviso | Colaboradores ativos sem valor no relatório |

---

## 5. Estrutura do projeto

```
05 - Sistema v2/
├── INICIAR_SISTEMA.bat
├── requirements.txt
├── backend/
│   ├── app/
│   │   ├── config.py      # colunas da IMPORTAÇÃO e padrões fixos
│   │   ├── parsers.py     # leitura de Empregados, Líquidos, DE/PARA e ERP
│   │   ├── db.py          # SQLite: cadastros, DE/PARA, configurações e lotes
│   │   ├── engine.py      # cruzamento e validações (função pura)
│   │   ├── exporter.py    # geração do .xlsx da IMPORTAÇÃO
│   │   ├── servico.py     # casos de uso (orquestração)
│   │   └── main.py        # API REST + interface estática
│   └── tests/test_engine.py
├── web/                   # interface em abas (HTML, CSS, JS), identidade visual Unità
└── data/                  # banco SQLite e arquivos temporários (não versionar)
```

**Testes**
```bash
python -m backend.tests.test_engine
```
Os testes usam dados sintéticos, sem dados da folha.

---

## 6. Pontos pendentes de confirmação

Itens do modelo atual que **não** estão implementados ou que precisam de decisão:

1. **Contrato da obra P049H.** O modelo atual usa contrato 2 para a P049H. O documento diz "sempre 1". Esta versão segue o documento.
2. **ESPECIEDOC.** O modelo atual preenche `ou`. O texto do documento está incompleto. Esta versão usa `ou`.
3. **Estagiários (benefício de R$ 465,00).** O modelo ajusta o valor líquido dos estagiários em R$ 465,00 entre salário e bolsa. Essa regra não foi implementada, pois não está descrita no documento.
4. **Cargos da Plugin (empresa ERP 68).** O DE/PARA de cargos atual não tem vínculos para a empresa 68. Os cargos ficam como pendência até serem cadastrados.
5. **Obra P053W.** Aparece no Relatório de Líquidos, mas não está na Lista de Obras do ERP enviada.
6. **Encargos.** Fora do escopo desta etapa, conforme o documento.

---

## 7. Informações ERP (API UAU)

A aba **Informações ERP** lê dados direto da UAU pela API. Somente consulta: rotas de gravação são bloqueadas no código.

- **Credenciais:** ficam no arquivo `06 - Informações de Acesso/Instruções de Acesso.txt`, na pasta ao lado do sistema. O sistema lê esse arquivo na hora de cada conexão e não copia os dados para lugar nenhum. Para usar outro caminho, defina a variável `IMPORTACAO_ACESSO_UAU`.
- **Passo a passo da API:** `05 - Instruções API`.
- **Seções:** Empresa e Obras, e Relação de Colaboradores.
- **Estrutura de Planejamento:** retirada do sistema por enquanto (consultar todas as obras deixava o sistema pesado). Referência para quando voltar: `Planejamento/ConsultarSaldoSIPlanejada` exige Empresa, Obra, Produto e Contrato; produto e contrato de cada obra podem ser lidos em `Planejamento/ConsultarServicoPlanejamentoPorObra` (campos `Prod_plt` e `Contrato_plt`).
- **Testes offline:** `python -m backend.tests.test_uau`.

## Empresas e obras novas da UAU (03/12/2026)

- **Ao abrir o sistema,** empresas e obras são lidas de novo na UAU em segundo plano (`/api/uau/consultas/empresas?atualizar=1` e `/api/uau/obras?atualizar=1`). A tela não espera: ela fica pronta na hora com o que já estava guardado.
- **Se vier empresa nova,** aparece um aviso com o código e o nome. A tela de Preenchimentos aberta é montada de novo, se não houver alteração por gravar.
- **O botão "Atualizar dados da UAU"** agora aparece também nas abas Empresa, Obra e Guias de encargos.

## Admitidos do benefício em Colaboradores e troca de empresa (03/12/2026)

**Admitidos do benefício admissional:**
- **Entram como linhas novas.** Cada pessoa (nome e CPF) da última planilha de benefício que ainda não está em Preenchimentos › Colaboradores aparece com o selo **Benefício**.
- **Empresa e obra vêm preenchidas** pelo par empresa + obra da planilha, quando ele já está ligado à UAU na aba Benefícios. Obra da planilha sem cadastro aparece na linha, com o atalho "ligar em Benefícios".
- **O cadastro vale para os salários seguintes.** Escolhendo o vínculo, empresa, obra e vínculo ficam gravados como "fora do Empregados" e valem para as importações de salário. Quando a pessoa passar a constar no Empregados, vale o DE/PARA normal.
- **O lançamento do benefício em si não muda.** Continua no vínculo de benefícios da obra (aba Benefícios).

**Troca manual de empresa e obra:**
- **O "alterar" troca também a empresa.** Escolhe-se uma empresa ativa na UAU e depois uma obra dela; a troca é gravada ao escolher a obra.
- **Sinalização:** o selo passa a "Empresa e obra alteradas manualmente". A linha mostra a empresa e a obra da contabilidade, e o "voltar à da contabilidade" desfaz.
- **Na IMPORTAÇÃO,** o aviso OBRA_MANUAL mostra a empresa e a obra novas e as originais.

## Leitura do PDF da Miraus e obra alterada manualmente (17/11/2026)

**PDF da Miraus ("Nenhum colaborador encontrado no PDF"):**
- **Causa:** a biblioteca pypdf 7, instalada na publicação de 16/11, junta as palavras do PDF ("BRAZ3 13/01/2025Analista").
- **Correção:** a leitura agora aceita o texto com ou sem espaços, e o `requirements.txt` fixa `pypdf<7` (o mesmo vale para o PDF da Marka).
- **Conferido** com o PDF modelo: 14 colaboradores, R$ 33.662,32.
- **Como continua funcionando:** a Miraus segue fora da nossa contabilidade. O PDF faz o papel do Empregados + Líquidos, e a empresa 43 / obra P021C são fixas.

**Obra alterada manualmente (Preenchimentos › Colaboradores):**
- **Trocar:** o botão **alterar**, ao lado da obra, troca a obra do colaborador por outra obra ativa da mesma empresa na UAU, no lugar da obra que vem da contabilidade. Vale para a nossa contabilidade e para a Miraus; a Marka e quem está fora do Empregados já escolhem a obra na aba.
- **Vínculo:** é o do DE/PARA de Cargo da nova obra ou o escolhido na própria linha. Sem nenhum dos dois, fica a pendência VINCULO_COLABORADOR.
- **Sinalização:**
  - na pessoa, o selo **"Obra alterada manualmente"**, com a obra da contabilidade e a data;
  - na célula da obra, "Contabilidade: …" e o botão **voltar à da contabilidade**;
  - na IMPORTAÇÃO, o aviso **OBRA_MANUAL**, que não trava.
- **Onde fica gravado:** por linha (CPF + empresa da contabilidade), na configuração `colaboradores_obra_manual`, sem tabela nova.
- **Rotas:** `POST /api/depara/colaboradores/obra-manual` e `.../obra-manual/remover`. A obra e o vínculo são conferidos na UAU.
- **Correção junto:** a aba Colaboradores podia receber, de uma montagem anterior ainda carregando o planejamento, item e situação de outra pessoa. Agora a montagem antiga para quando há uma nova.

## Histórico mais rápido e 13º como base de rateio (18/12/2026)

**Desempenho:** a lista do Histórico lia cada gravação inteira (todas as linhas), uma consulta ao banco por gravação, só para mostrar as empresas. Agora as empresas vêm do resumo, numa consulta só, e só as gravações antigas sem essa lista leem as linhas, todas juntas. Validações › Saldo do planejamento fazia quatro consultas por gravação; agora são três no total. O aviso de "empresa já importada no mês" também passou a consultar tudo de uma vez. Na versão publicada cada consulta é uma ida ao Supabase pela rede, então o ganho cresce com o número de gravações.

**Base de rateio pelo 13º:** em Preenchimentos › Guias de encargos, a empresa **sem nenhum salário gravado** no Histórico pode usar uma gravação de **13º Salário** como base de rateio. Ela aparece como "13º MM/AAAA" na lista.
- Empresa com algum salário gravado continua vendo só os salários. O 13º não aparece, e o salvar recusa.
- Se a empresa usava o 13º e depois ganha um salário gravado, a base de 13º deixa de valer e é preciso escolher um salário.
- Na IMPORTAÇÃO ENCARGOS, o texto da base mostra "13º de MM/AAAA" no lugar de "salários de".

## Fornecedor do INSS e do FGTS (16/12/2026)

- Os fornecedores estavam invertidos. Agora são **INSS = fornecedor 3** (insumo TR00004) e **FGTS = fornecedor 441** (insumo TR00013) (`config.ENCARGOS`).
- Gravações de encargos feitas antes continuam com o fornecedor antigo. Para corrigir uma gravação que ainda não virou processo no UAU, grave os encargos de novo.

## Insumo do INSS e do FGTS (16/11/2026)

- Os códigos estavam invertidos. Agora são **INSS = TR00004** e **FGTS = TR00013** (`config.ENCARGOS`).
- Gravações de encargos feitas antes continuam com o código antigo. Para corrigir uma gravação que ainda não virou processo no UAU, grave os encargos de novo.

## Colaboradores excluídos, velocidade das telas e telas menores (13/11/2026)

**Excluir colaborador (quem saiu da empresa):** em Preenchimentos › Colaboradores, cada linha tem o botão **Excluir**. Para excluir vários de uma vez, use as caixas de seleção e **Excluir selecionados**. A caixa do cabeçalho marca só as linhas visíveis: dá para filtrar por "demitido" e marcar todas. A situação na folha (ex.: Demitido) aparece abaixo do cargo.
- A exclusão vale para **uma linha da aba**: CPF + empresa na contabilidade (`CPF|código`; `CPF|avulso` para quem está fora do Empregados). A mesma pessoa demitida numa empresa e trabalhando em outra (ex.: Miraus) continua visível na outra.
- Nada é apagado. Classificação, destino e cadastro fora do Empregados continuam gravados, e a IMPORTAÇÃO não muda. A lista fica na configuração `colaboradores_excluidos`, sem tabela nova no banco.
- **Restaurar:** a lista "Colaboradores excluídos da lista", no fim da aba, devolve a linha como estava.
- **Volta sozinho:** se a pessoa tiver pagamento num envio feito depois da exclusão, vindo do mesmo envio de onde a linha vem, e não tiver outra linha à vista, ela reaparece com o selo "Voltou a receber". Assim nenhuma pendência da IMPORTAÇÃO fica escondida.
- Rotas: `POST /api/depara/colaboradores/excluir` (`[{chave, nome, empresa}]`) e `POST /api/depara/colaboradores/restaurar` (`{chave}`). Ambas são de importador ou admin.

**Velocidade:**
- **Respostas comprimidas (gzip).** A lista de colaboradores caiu de 763 KB para 65 KB e o planejamento das obras de 1,1 MB para 102 KB.
- **Cache da UAU na versão publicada.** Passados 30 minutos, a tela recebe na hora o que está guardado. O servidor indica no cabeçalho `X-Uau-Renovar` o que venceu, e a tela pede a atualização em `/api/uau/renovar`, numa chamada à parte que ninguém espera. É o mesmo comportamento do sistema local, que atualiza em segundo plano. Antes, na Vercel, a tela esperava a UAU (até ~30 s no planejamento de muitas obras). Fora de uma chamada da tela, o vencido continua sendo lido na hora.
- **Obras da UAU numa chamada só** (`/api/uau/obras`), em vez de uma por empresa. Na Vercel, cada chamada pode abrir uma instância nova. Empresas e obras também ficam guardadas na tela por 10 minutos.
- **"Atualizar dados da UAU"** agora também esquece o planejamento que a tela tinha guardado. Antes, o vínculo novo só aparecia ao recarregar a página.
- **Colaboradores:**
  - o item já classificado aparece na hora, e o planejamento só confere e libera a troca;
  - o planejamento é pedido junto com os nomes da UAU, não depois;
  - colaboradores excluídos não entram na consulta do planejamento.
- **Guias de encargos e IMPORTAÇÃO ENCARGOS:** as gravações de salário são lidas numa consulta só (`db.linhas_das_gravacoes`) e guardadas em memória enquanto não mudam. Antes era uma consulta por gravação, com todas as linhas, a cada abertura.
- **Sinal de carregamento:** uma barra fina no topo enquanto há chamada em andamento, e "Carregando…" com indicador nos blocos ainda vazios. A tela não fica mais em branco.

**Telas menores (revisão em 1366, 1280, 1024 e 768 px):**
- **Colaboradores.** A tabela tinha 2.102 px e a coluna Item ficava no fim, com 52 px. Agora ela cabe em 1366 px:
  - CPF e cargo ficam abaixo do nome;
  - Empresa e Obra ficam numa coluna só;
  - código e descrição do serviço ficam juntos;
  - o campo Item tem pelo menos 140 px.
- **Guias de encargos:**
  - o cabeçalho (Empresa UAU, Base de rateio, INSS, FGTS…) fica preso no topo ao rolar;
  - a grade cabe em 1366 px (antes transbordava);
  - abaixo de 1250 px, quando cada empresa vira um cartão, cada campo mostra o próprio nome.
- **Validações e "Como cada coluna é preenchida":** o texto quebra linha em vez de empurrar a tabela para fora da tela.
- A página não rola para o lado em nenhuma das larguras. Em 768 px, as tabelas de Cargo e Validações rolam dentro da própria área.

## Benefício admissional (27/10/2026)

- **Inserção de Arquivos › Benefício admissional (Excel):** planilha com Empresa e Obra (códigos do UAU), CPF, Função, Valor e Benefício (aceita também "Cargo", "Tipo do benefício", "Lançamento"; "Nome" é opcional). Envie sozinha; o Empregados é opcional (vale o do último envio, só para o banco/TIPOEMISSAO).
- **ITEMPROCESSO sempre IS01715** (29/10/2026), qualquer que seja o benefício ou a obra; o nome do benefício na planilha é só a descrição da linha. (O antigo cadastro "Parâmetros › Benefícios admissionais", nome → código, foi retirado da tela.)
- Cada linha vira uma linha da IMPORTAÇÃO para o colaborador: fornecedor = pessoa do CPF na UAU; vínculo pela **função** (Preenchimentos › Cargo, onde as funções da planilha aparecem com o selo "Benefício"); item/serviço pela classificação do colaborador (Preenchimentos › Colaboradores, onde os admitidos que ainda não estão no Empregados aparecem com o selo "Benefício").
- Cada envio é uma gravação própria no Histórico (competência `AAAA-MM-<lote>`), pois há várias planilhas no mesmo mês; gravar de novo o mesmo envio substitui a gravação dele.

## Validações › Saldo do planejamento (27/10/2026)

- Soma, por empresa, obra, produto/contrato, vínculo, item, serviço e mês (MESPL), as linhas 100% OK das gravações do Histórico que ainda não viraram processo (gerado/enviando ficam fora) e compara com o saldo do mês no planejamento (`ConsultarSaldoSIPlanejada`, `TotalDisponivelMes`). "Falta inserir" = a lançar − saldo.
- É possível marcar quais gravações entram na conta; "Atualizar saldo da UAU" relê o planejamento (sem isso vale o cache).
- **Gerar Processos:** antes de enviar (lote ou linha), o sistema confere o saldo das linhas que vão ao UAU e pede confirmação quando falta saldo.

## Contabilidade Marka – Extrato Mensal em PDF (27/10/2026)

- **Inserção de Arquivos › Contabilidade Marka – Extrato Mensal (PDF):** envie sozinho (um ou mais PDFs). Cada PDF faz o papel do Empregados + Relatório de Líquidos: nome, CPF, cargo (sem o código), situação, centro de custo ("CC x · Depto y") e o **Líquido** de cada colaborador. Líquido zero vira aviso e não entra. A soma lida é conferida com o "Líquido Geral" do PDF (se não bater, o arquivo é recusado: o layout mudou).
- **Empresa:** sempre **45** (Marka Prime) no UAU. O código da empresa na Marka fica guardado como 90000 + código (ex.: 193 → 90193) só para identificar os colaboradores da Marka.
- **Obra, vínculo e item: tudo na aba Preenchimentos › Colaboradores**, por colaborador (selo "Marka"): primeiro a **obra** (obras ativas da empresa 45), depois o **vínculo de planejamento** (do planejamento daquela obra) e então o **item**, como para os demais. Obra e vínculo são gravados na hora (tabela `colaborador_destino`, por CPF) e conferidos na UAU; trocar a obra pede o vínculo de novo. As abas Empresa, Obra e Cargo não mostram a Marka. Pendências: "Colaborador da Marka sem obra" / "sem vínculo de planejamento".
- Na IMPORTAÇÃO: o tipo (salários, adiantamento ou 13º) e as datas — o mesmo fluxo da nossa contabilidade (estagiário com bolsa + VT inclusive). O PDF não traz banco: TIPOEMISSAO fica em branco.
- **Histórico:** a gravação fica com competência `AAAA-MM-marka` ("Salários 10/2026 · Marka"), separada da folha da nossa contabilidade do mesmo mês. Encargos: a gravação Marka aparece como base de rateio da empresa 45 (a competência dos encargos usa só AAAA-MM).
- A aba Colaboradores mostra o último Empregados da nossa contabilidade **mais** os colaboradores do último Extrato da Marka; o "último Empregados" usado no consignado/benefício ignora os lotes da Marka.

## Guia por código de barras: tipo de emissão e forma de pagamento (09/11/2026)

- O UAU só aceita código de barras com **TipoEmissao**, **FormaPagamento** e **TipoPagamento** preenchidos (a mesma regra da rota `ValidaDadosPagamentoParaAceitarCodigoDeBarras`). Tudo automático, pelo código colado — o usuário não preenche nada além do código:
  - TIPOEMISSAO: "Débito Eletrônico";
  - FORMAPAGAMENTO: **30** boleto do Itaú (começa com 341), **31** boleto de outro banco, **13** guia de arrecadação (começa com 8);
  - TIPOPAGAMENTO: **20**.
- Os valores foram conferidos em ~2.100 parcelas com código de barras já lançadas no UAU (todas com tipo 20 e Débito Eletrônico; forma 30/31 conforme o banco e 13 nas guias que começam com 8).
- Gravações feitas antes (sem essas colunas): o envio calcula os três pelo código, sem precisar gravar de novo.

## Gravações de encargos por guia (09/11/2026)

- Antes havia uma gravação de encargos por mês: gravar outra guia (ex.: SECONCI da empresa 38) tentava substituir a do mês (SINTRACON da 45, já com processos no UAU) e era recusada. Agora cada gravação é identificada pelas guias que leva (empresa × encargo): guias diferentes viram **outra gravação** do mês (competência `AAAA-MM-<código>`); as mesmas guias substituem só a gravação delas, e só se ela ainda não tem processos no UAU. A base de rateio (salários) é só o peso e não amarra as gravações.
- Se alguma guia da tela já está em outra gravação do mês, a tela pede confirmação antes de gravar (risco de pagamento em dobro).

## Vínculo dos encargos (09/11/2026)

- Os encargos continuam rateados pelos salários da empresa (por obra), mas o **INSUMO** passa a ser o do encargo (`ENCARGOS[].vinculo`): FGTS, IRRF e INSS → **IP00641** (Encargos sobre folha de pagamento); SINTRACON, SECONCI e Seguro de Vida (PASI) → **IP00642** (Sindicato/Seconsi referente à folha).
- Item, serviço, produto e contrato: a linha desse vínculo no planejamento da obra. Nas obras **DHOH, JDHO e DHO** (`OBRAS_ENCARGO_POR_COMPOSICAO`), a linha da mesma composição (serviço) da função do colaborador; nas demais, a da mesma composição ou, se o vínculo tiver uma linha só, ela. Salários que caem na mesma linha somam (uma linha de rateio por linha do planejamento).
- Obra sem o vínculo, ou obra administrativa sem a composição: a linha fica incompleta (o valor não se perde) e aparece a pendência **ENCARGO_SEM_VINCULO** com a obra e o vínculo. Em 09/11/2026, DHO, DHOH, P051C, P051Y e PLUGN não tinham IP00641/IP00642 no planejamento.

## Benefício admissional pela aba LANÇAMENTO (06/11/2026)

- A planilha (modelo em `08 - Modelo Benefício`) é lida sempre pela aba **LANÇAMENTO**: Nome, CPF, Cargo, Obra, Empresa e Valor (arredondado em centavos). Empresa e obra vêm **pelo nome** (sistema de RH).
- **Destino:** cada par empresa + obra da planilha é ligado uma única vez à empresa/obra do UAU em **Preenchimentos › Benefícios** (tabela `beneficio_destino`). Ao enviar a planilha, o par é ligado sozinho quando os colaboradores dele já cadastrados (Empregados + DE/PARA ou fora do Empregados) estão todos na mesma obra do UAU ("pelo cadastro"). Sem isso, a tela mostra uma sugestão pelo nome (só quando única) para o usuário confirmar em "usar", ou ele escolhe empresa e obra.
- **Lançamento:** sempre no insumo **IS01715** e no **vínculo de benefícios** do planejamento da obra (vínculos com "Benefício" na descrição). Com uma única opção (ex.: IP00047 – Benefícios (Plano de Saúde e afins), um item), é escolhido sozinho; com várias (ex.: JDHO) ou nenhuma, o usuário escolhe na mesma tela (sem nenhum de benefícios, qualquer vínculo do planejamento) — tabela `beneficio_vinculo`.
- Pendências: BENEFICIO_DESTINO (par sem empresa/obra do UAU) e BENEFICIO_VINCULO (obra sem vínculo de benefícios definido). O benefício saiu das abas Cargo e Colaboradores (não usa mais cargo nem classificação por colaborador). Lotes no layout anterior (empresa/obra com código do UAU) continuam lidos.

## TIPOEMISSAO, BANCO e CONTA (05/11/2026)

- **TIPOEMISSAO** (salário, adiantamento, 13º e benefício): colaborador com "ITAU" no Nome Banco do Empregados = **Débito C/C**; os demais (ou sem banco conhecido) = **Débito Eletrônico**. Consignado e encargos: em branco. Vai também no `TipoEmissao` da parcela do GerarProcesso (o campo "Tipo emissão Itaú" de Parâmetros saiu: vale o da linha). Gravações anteriores mantêm o que foi gravado; para a regra nova, grave a importação de novo.
- **BANCO e CONTA:** conta pagadora por empresa UAU em **Parâmetros › Banco e conta por empresa** (já vem com 8 = 341 / 98423-0 e 68 = 341 / 97787-9). Vai em todas as linhas da empresa (pagamentos e encargos) e no `Banco`/`Conta` da parcela do processo. Empresa sem cadastro: aviso BANCO_CONTA_EMPRESA na IMPORTAÇÃO e o cartão marca "Preencher" — não trava a gravação, a extração nem o envio.

## Contabilidade Miraus, vínculos sem verba e Gerar Processos (05/11/2026)

- **Miraus – Líquido da Folha (PDF):** caixa própria em Inserção de Arquivos (envie sozinha). Todos os colaboradores vão para a **empresa 43, obra P021C** (`config.MIRAUS`). O vínculo de planejamento sai da função, na aba **Cargo** (linhas com o selo "Miraus"), e o item da aba Colaboradores. O PDF não traz competência nem cálculo: valem o tipo (salário/adiantamento/13º) e o mês de referência da IMPORTAÇÃO. A leitura (`parsers.ler_liquido_miraus`) confere quantidade e soma com o "Total Geral da Empresa".
  - O pypdf às vezes quebra palavras e números desse PDF ("Serv ente", "2.1 63,23", CPF com espaço): valores e CPFs são lidos sem os espaços; funções iguais sem os espaços viram um nome só (o já conhecido de envios anteriores ou, no primeiro, o com menos espaços), para o DE/PARA de cargo valer de um mês para o outro.
  - Código reservado 80043 na contabilidade (`MIRAUS_COD_EMPRESA`), fora das abas Empresa/Obra. A gravação fica `AAAA-MM-miraus-<lote>` ("Salários · Miraus"); o arquivo de extração leva `_MIRAUS`.
- **Vínculos sem verba antes de gravar:** na IMPORTAÇÃO (e na IMPORTAÇÃO ENCARGOS), assim que há linhas 100% OK, o sinal de saldo traz também o quadro "Vínculos sem verba no planejamento": empresa/obra, vínculo, item/serviço, saldo do mês, necessário e falta. "Consultar saldo de novo" relê o planejamento na UAU (`?atualizar=1`), para conferir depois de inserir a verba.
- **Gerar Processos:** durante o envio a tela continua se atualizando a cada 2 s, mas mantém a rolagem da página e da tabela. Os indicadores (Geradas, Incompletas, Pendentes, Com erro, Conferir no UAU…) são clicáveis e filtram a tabela; o filtro continua valendo durante o envio. Corrigido também o botão "Conferir no UAU", que falhava ("conferir is not a function").

## Só o Relatório de Líquidos, sem Empregados (03/11/2026)

- O arquivo de Empregados passou a ser **opcional** no envio do Relatório de Líquidos. Sem ele, o lote usa todos os colaboradores já cadastrados: a junção de todos os Empregados enviados antes (um por CPF, vale o envio mais recente; `db.colaboradores_cadastrados`), além dos cadastrados à mão em Colaboradores.
- CPFs do líquido sem cadastro são sinalizados logo após processar (alerta com a quantidade) e ficam como pendência SEM_CONTABIL na IMPORTAÇÃO, com link para Preenchimentos › Colaboradores.
- Nesse caso o aviso "ativos sem líquido" (SEM_LIQUIDO) não aparece, porque o cadastro tem colaboradores de todas as empresas. A origem do lote fica marcada com `empregados_do_cadastro`.

## Colaboradores fora do arquivo de Empregados (30/10/2026)

- Quem está no Relatório de Líquidos mas não no Empregados aparece sozinho na aba **Preenchimentos › Colaboradores** com o selo "Fora do Empregados". Também dá para cadastrar antes pelo CPF (campo "Colaborador fora do arquivo de Empregados"); o nome vem da pessoa na UAU.
- Para essas pessoas, empresa, obra e vínculo de planejamento são escolhidos **uma única vez** na própria aba (conferidos na UAU, gravados na hora; trocar a empresa limpa a obra, trocar a obra limpa o vínculo). Depois, o item é escolhido como para os demais. Vale para todas as importações seguintes (tabela `colaborador_avulso`).
- No processamento, se o CPF não está no Empregados e tem esse cadastro, a linha usa empresa/obra/vínculo dele. Sem cadastro continua a pendência SEM_CONTABIL (agora com link para Colaboradores); cadastro incompleto gera AVULSO_INCOMPLETO. Se a pessoa passar a constar no Empregados, vale o DE/PARA normal. O link "remover" apaga o cadastro.

## Gravação do mês por empresa e sinal de saldo (30/10/2026)

- **Cada importação é uma gravação própria no Histórico** (decisão de 30/10/2026, substitui a junção por empresa feita no mesmo dia): salário, adiantamento, 13º, consignado, benefício e Marka. A competência da gravação é `AAAA-MM-<lote>` (Marka: `AAAA-MM-marka-<lote>`); a gravação guarda o `lote_id` e só as linhas daquela importação. A próxima importação do mês (ex.: outra empresa) vira outra gravação. Gravar de novo a mesma importação substitui só a gravação dela (mantém o id) e é recusado se ela já tem processos no UAU.
- **Aviso de pagamento em dobro:** ao gravar, se alguma empresa da importação já está em outra gravação do mesmo tipo e mês (mesma fonte), a tela pede confirmação antes de criar outra gravação.
- **Histórico:** cada cartão mostra as empresas importadas (código e nome na UAU). As opções de base de rateio dos encargos e a lista de gravações do saldo mostram a data/empresas para diferenciar gravações do mesmo mês. Encargos continuam com uma gravação por mês.
- Migração (30/10/2026, com backup): a gravação 19 (que tinha juntado as empresas 69 e 57) foi separada — 19 = importação da 69 (13 linhas), 20 = importação da 57 (19 linhas); os 32 processos do UAU foram levados junto e conferidos na UAU (fornecedor e valor).
- **Sinal de saldo** nas telas IMPORTAÇÃO e IMPORTAÇÃO ENCARGOS: "Saldo suficiente" / "Saldo insuficiente: N destino(s) · falta R$ X" (link para Validações › Saldo do planejamento). Considera só as linhas desta importação: as 100% OK antes de gravar; depois de gravada, as das empresas dela que ainda não viraram processo. Carrega depois da tela (`/api/lotes/{id}/saldo-planejamento`, `/api/encargos/saldo-planejamento`). A validação completa (todas as gravações juntas) continua em Validações.
- **Competência do .xls (correção):** com a leitura direta do .xls (29/10), a célula de data vinha como número serial do Excel e a competência ficava "46296.0". Agora as datas do .xls viram data; envios desse período são lidos como o mês certo (`parsers.data_excel`), e a gravação 19 foi corrigida para 2026-10 (backup antes).

## Desempenho (29/10/2026)

Medido com a UAU real (cache vazio) e os arquivos-modelo da contabilidade:

| O quê | Antes | Depois |
|---|---|---|
| Ler o Empregados em .xls | 5,9 s (abria o Excel) | 0,07 s |
| Obras das 11 empresas do DE/PARA | 12,8 s (uma consulta inteira por empresa) | ~1,3 s (uma consulta para todas) |
| Processar Empregados .xls + Líquidos (cache vazio) | ~20 s | 3,4 s |
| Telas com o cache quente | — | 0,1–0,4 s |

- **.xls da folha:** o arquivo exportado grava no índice a posição errada do início da planilha (registro BOUNDSHEET); o sistema corrige essa posição em memória e lê com o xlrd. Se o arquivo vier num formato que a correção não resolve, continua a conversão pelo Excel.
- **Cache da UAU** (`uau._com_cache`): passados 30 min, a tela recebe na hora o que está em memória e a UAU é consultada de novo em segundo plano. Consulta na hora só acima da idade máxima (12 h para empresas/obras/pessoas; 2 h para o planejamento, que traz saldo) ou com "atualizar". CPF sem cadastro na UAU é consultado de novo (a cada 2 min), para um colaborador recém-cadastrado aparecer logo. Várias telas pedindo a mesma consulta: só uma vai à UAU.
- **Em paralelo:** lotes de CPFs, os saldos de cada produto/contrato do planejamento e o planejamento de várias obras numa chamada só (`/api/uau/planejamento-obras`, usado nas abas Colaboradores e Cargo — o navegador só abre 6 conexões por vez).
- **Ao iniciar o sistema**, o cache é aquecido em segundo plano: empresas, obras, pessoas do último Empregados e o planejamento das obras em uso. A primeira abertura de Colaboradores logo depois de iniciar ainda pode levar ~10 s (tempo da própria UAU para o planejamento de ~16 obras); depois fica instantânea.

## Vencimento nunca anterior a hoje — todos os lançamentos (29/10/2026)

- Salários, adiantamento, 13º, consignado, benefício admissional, Contabilidade Marka e encargos: não se lança pagamento vencido.
- Vencimento do topo da IMPORTAÇÃO: o "Gravar dados" recusa data anterior a hoje; um vencimento salvo que já passou deixa as linhas incompletas (pendência "Vencimento já passou").
- Encargos: a mesma regra no vencimento de cada guia (ver abaixo).
- **Gerar Processos** recusa enviar processo novo com vencimento anterior a hoje, em qualquer gravação (ex.: gravada antes e enviada depois do vencimento): informe a nova data e grave de novo. Completar um processo já gerado não é bloqueado.

## Guias de encargos: vencimento e pagamento por guia (29/10/2026)

- Em **Preenchimentos › Guias de encargos**, logo abaixo do valor de cada guia (empresa × encargo) com valor: **vencimento**, **forma de pagamento** (Código de barras ou Pix copia e cola) e o campo para **colar o código**. Tudo é salvo no botão "Salvar guias" (config `pagamentos_guias`).
- O vencimento da guia vale para todas as linhas do rateio dela; o vencimento geral da IMPORTAÇÃO não se aplica aos encargos. Guia sem vencimento: linhas incompletas e pendência "Guia sem data de vencimento".
- **Não se lança pagamento vencido:** o vencimento da guia tem que ser hoje ou depois. A data anterior a hoje é recusada no "Salvar guias"; uma guia salva que venceu depois fica com as linhas incompletas (pendência "Guia com vencimento já passado"); e o Gerar Processos recusa enviar linha de encargo vencida (ex.: gravada antes e enviada depois do vencimento) — corrija a data na guia e grave os encargos de novo. Completar um processo já gerado não é bloqueado.
- **Código de barras:** ficam só os dígitos (aceita o código de 44 ou a linha digitável de 47/48); vai na coluna CODIGOBARRAS e na parcela do processo (`CodigoDeBarras`). **Pix:** tem que começar com 000201 (padrão do Pix copia e cola); vai na parcela (`PixCopiaCola`). A planilha do modelo não tem coluna de Pix, então ele não sai na extração em Excel.
- A forma de pagamento escolhida só define em qual campo o código vai; o `TipoEmissao` da parcela não é preenchido para os encargos.

## Gerar Processos com a UAU instável (27/10/2026)

Com 4 linhas enviadas ao mesmo tempo, o banco da UAU entrava em deadlock e o serviço caía (HTTP 503); conexões que caíam sem resposta deixavam processos criados no UAU marcados aqui como "erro" (risco de duplicar no reenvio).

- **Uma escrita por vez:** as linhas são enviadas uma a uma (`PROCESSOS_EM_PARALELO = 1`) e toda escrita na UAU passa por uma trava única.
- **HTTP 502/503 (UAU fora do ar):** nada foi gravado; o sistema espera 5, 15 e 30 s e repete. Se continuar fora, a linha fica "erro" e o envio é **pausado**: as linhas seguintes ficam pendentes ("Clique em Gerar de novo em alguns minutos").
- **Deadlock, HTTP 504 ou conexão caída sem resposta:** a UAU pode ter gravado. Antes de repetir, o sistema procura no UAU (só leitura) um processo da mesma empresa/obra, fornecedor, item e valor criado hoje. Achou: registra como gerado e só completa. Não achou: repete (até 3 vezes). Não conseguiu conferir: a linha fica "Conferir no UAU".
- **Consultas** (leitura) com a UAU indisponível esperam e repetem sozinhas.
- **Conferir no UAU** (roda ao abrir Gerar Processos): linhas com erro incerto ou "enviando" cujo processo existe no UAU passam a "gerado" (o Gerar só completa o documento fiscal e a observação, sem duplicar).
- Documento fiscal e observação também esperam e repetem; antes de repetir o documento, confere se ele já está na parcela.