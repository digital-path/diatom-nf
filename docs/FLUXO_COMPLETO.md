# Fluxo completo do Diatom NF

Este documento descreve o comportamento atual do código, sem apresentar uma
arquitetura idealizada. Ele deve ser consultado junto com o código-fonte e
atualizado quando uma etapa, função, evento ou representação do Sage X3 mudar.

## 1. Visão geral

O Diatom NF recebe XMLs de NF-e modelo 55, persiste os dados no PostgreSQL,
procura um pedido de compra no Sage X3, associa os itens, cria produtos ou
pedidos quando necessário, cria a recepção no X3, cria o faturamento e envia o
faturamento para validação no Sage IVA.

A API FastAPI e os workers compartilham o mesmo código e a mesma imagem Docker.
A execução pesada não acontece dentro da requisição HTTP: ela é dividida em
eventos da tabela `outbox_events`, consumidos pelo poller e executados por
workers RQ.

Componentes de execução:

| Componente | Arquivo de entrada | Responsabilidade |
|---|---|---|
| API | `main.py` | Rotas HTML e API REST, importação inicial e ações manuais |
| Poller | `app/workers/poller.py` | Buscar eventos prontos e enfileirá-los no Redis |
| Worker RQ | `app/workers/worker.py` | Consumir a fila `domain` |
| Fila | `app/workers/queue.py` | Conexão Redis e fila RQ |
| Jobs | `app/workers/jobs.py` | Regras de cada etapa do processamento |
| Helper de itens | `app/workers/helper.py` | Busca/criação de artigo e montagem do vínculo local |
| PostgreSQL | `app/db/session.py` | Sessões assíncronas SQLAlchemy |
| Sage X3 | `app/core/integrations/x3.py` | Cliente HTTP compartilhado, retry e registro das chamadas |
| Alembic | `alembic/` | Versionamento exclusivo do schema |

O `main.py` registra os routers em `app/api/router.py`. As telas ficam em
`app/templates/`, o JavaScript em `app/static/js/` e as regras de negócio nos
módulos de `app/modules/`.

## 2. Organização dos módulos

| Caminho | Responsabilidade |
|---|---|
| `app/modules/xml_import/` | Upload, parser da NF-e, modelos do XML, matcher, associação manual e API de validação |
| `app/modules/tracking/` | Status do documento, listagem, linha do tempo e consultas de acompanhamento |
| `app/modules/purchase_order/` | Mapeamentos YITM/YITF/YPOH, consulta de artigos, criação de pedidos e divergências |
| `app/modules/reception/` | Consulta e persistência da recepção, montagem e interpretação de YPTH |
| `app/modules/billing/` | Consulta, criação e persistência do faturamento YPIH |
| `app/modules/supplier/` | Cadastro de fornecedor no X3 |
| `app/modules/application_settings/` | CFOPs configurados como uso e consumo |
| `app/modules/outbox/` | Persistência, claim, retry e decoração dos jobs |
| `app/modules/integration_monitoring/` | Histórico de requisições e respostas do X3 |
| `app/modules/change/` | Alteração de pedido existente, remoção de linha e comando YVALIDFAT |
| `app/core/` | Configuração, logging, SOAP, cliente X3 e enums de domínio |
| `app/shared/` | Modelos e serviços usados por mais de um módulo |
| `app/workers/` | Poller, fila, jobs, helper compartilhado e configuração de retry |
| `test/` | Testes unitários e testes de fluxo com mocks |

## 3. Modelo local e relação entre as entidades

As principais tabelas são:

| Tabela | Modelo | Papel |
|---|---|---|
| `document_tracking` | `DocumentTrackingModel` | Processo fiscal, status, código de rastreamento e pagamento no cartão |
| `xml_import` | `XMLImportModel` | Cabeçalho da NF-e, fornecedor, estabelecimento e vínculo com o tracking |
| `xml_import_items` | `XMLImportItems` | Itens extraídos da NF-e |
| `xml_import_change` | `XMLImportChangeModel` | Auditoria das correções administrativas e do YITF |
| `item_match_result` | `ItemMatchResult` | Vínculo do item XML com a linha/artigo do X3 e estado do YITF |
| `purchase_order` | `PurchaseOrderModel` | Pedido vinculado à nota e classificação `tipo_associacao` |
| `reception` | `ReceptionModel` | Código da recepção `PTHNUM` |
| `billing` | `BillingModel` | Número do faturamento `NUM` |
| `outbox_events` | `OutBoxEventModel` | Eventos assíncronos e seus estados |
| `consumption_cfop` | `ConsumptionCfopModel` | CFOPs de uso e consumo configurados |
| `x3_integration_log` | `X3IntegrationLogModel` | Requisição, resposta, erro e duração de cada tentativa no X3 |

Relação resumida:

```text
document_tracking 1 ─── 1 xml_import 1 ─── N xml_import_items
        │                                      │
        │                                      │ 1
        │                                      ▼
        ├── 0..1 purchase_order         1 item_match_result
        ├── 0..1 reception
        ├── 0..1 billing
        └── N outbox_events
```

`PurchaseOrderModel.tipo_associacao` foi criado para preservar a classificação
`CONVENCIONAL` ou `USO_CONSUMO`. A decisão é feita pelos CFOPs das linhas
consultadas no pedido do X3, não pelo CFOP individual da NF-e.

Cada `ItemMatchResult` também preserva:

- `yitf_status`: `NOT_REQUIRED`, `PENDING`, `PROCESSING`, `DONE` ou `ERROR`;
- `yitf_error`: última falha do YITF;
- `yitf_updated_at`: instante da última mudança.

O `ITMREF` do YITM é gravado nesse vínculo antes do YITF. Assim, um retry não
depende de a consulta por NCM já enxergar o artigo recém-criado.

## 4. Fluxo completo de uma NF-e

### 4.1 Recebimento e importação do XML

**Caminho de execução:**

```text
POST /api/v1/xml/import
└── app.modules.xml_import.api.import_xml()
    ├── app.modules.xml_import.deps.file_extract()
    │   └── XMLHandlerFactory.get_handler()
    │       └── NFe55.can_handle()
    │       └── NFe55.extract()
    │           └── NFeSchema.from_extracted_data()
    │               └── tipo_estabelecimento()
    ├── TrackingService.create()
    │   ├── DocumentCounterService.generate_quotation_code()
    │   └── TrackingRepository.create_tracking()
    ├── XMLImportService.create_xml_import()
    │   └── XMLImportRepository.create()
    ├── XMLImportService.create_xml_import_items()
    │   └── XMLImportRepository.create_items()
    ├── OutBoxService.create()
    │   └── event_type = find_purchase_order
    └── session.commit()
```

`import_xml()` recebe o arquivo, valida a extensão, cria o tracking, salva o
cabeçalho e os itens da NF-e e grava o primeiro evento no Outbox. O handler
`NFe55` usa XPath por `local-name()`, portanto não depende dos prefixos XML do
documento.

O parser extrai:

- chave, número e série da NF-e;
- emitente e destinatário;
- datas e valor total;
- UF do emitente e do destinatário, usada para calcular `same_uf`;
- itens com NCM, descrição, unidade, quantidade, preço, total e CFOP;
- tentativa de estabelecimento pelos CNPJs conhecidos em
  `tipo_estabelecimento()`.

O estabelecimento não encontrado no upload pode ser resolvido depois por
`XMLImportService.ensure_estabelecimento()`, que consulta `YVSPYT8`. O
fornecedor inicialmente vazio é resolvido por
`XMLImportService.ensure_supplier()`.

### 4.2 Interpretação dos itens

O cabeçalho e os itens são convertidos por
`NFeSchema.from_extracted_data()` e `NFeItemSchema.from_extracted_data()`. O
repositório transforma os itens em `XMLImportItems` com
`XMLImportItems.from_extracted_data()`.

O campo `XMLImportItems.product_code` contém o NCM extraído neste código atual.
Ele é usado para consultar `ITMMASTER` por `XQNCMCOD`; não é o código interno do
item no X3.

`ItemMatchResult.status` é obrigatório no banco. Vínculos provisórios criados
antes do YITF recebem explicitamente `ERPStatus.SEM_DIVERGENCIA`; atualizações
com `MatchExtra.status=None` preservam o status existente em vez de gravá-lo
como nulo.

### 4.3 Tracking e status

`TrackingService.create()` gera um código por meio de
`DocumentCounterService` e cria `DocumentTrackingModel` com status
`RECEIVED`.

Os estados de processamento ficam em `FiscalDocumentStatus`. Os estados do XML
ficam em `XMLStatus`. `resolve_front_status()` combina os dois para a interface.
A tela de acompanhamento consulta `TrackingService.xmls_list()` e
`tracking_to_dict()`; a linha do tempo é montada por
`build_tracking_timeline()`.

### 4.4 Fornecedor

No job `find_purchase_order`, `ensure_estabelecimento()` roda antes de
`ensure_supplier()`.

**Caminho do fornecedor:**

```text
XMLImportService.ensure_supplier()
├── XMLImportService.fetch_suppliers()
│   ├── mount_supplier_url()
│   ├── fetch_suppliers_client()
│   └── parser_suppliers_name_response()
└── XMLImportService.create_supplier()          # quando não encontra
    ├── XMLImportService.search_cnpj_in_receita()
    │   └── app.shared.clients.cnpj_search.search_cnpj()
    ├── supplier.integrations.x3.mapper.parse_xml_supplier()
    ├── core.soap.envelope.create_xml_envelope()
    │   └── publicName = YBPS
    └── supplier.integrations.x3.client.create_supplier()
        └── supplier.integrations.x3.parser.extrair_campos_resposta()
```

Se o fornecedor já existe, `fornecedor_status` fica `EXISTENTE`. Se foi criado,
fica `CRIADO`. O código retornado é salvo em `XMLImportModel.codigo_fornecedor`.

### 4.5 Estabelecimento

`XMLImportService.ensure_estabelecimento()`:

1. reutiliza `xml_import.estabelecimento`, quando já preenchido;
2. tenta o mapa determinístico de `tipo_estabelecimento()`;
3. consulta `YVSPYT8` por CNPJ com `find_estabelecimento()`;
4. persiste o código em `XMLImportModel.estabelecimento`.

O valor salvo é usado no pedido (`POHFCY`), na recepção (`PRHFCY`), no
faturamento (`FCY`) e no novo YITF (`STOFCY`).

## 5. Pesquisa, associação e criação do pedido

### 5.1 Evento `find_purchase_order`

**Caminho de execução:**

```text
app.workers.jobs.find_purchase_order()
├── XMLImportService.find_outbox_by_id()
├── verifica tracking.automatic_order_match_blocked
├── _build_matcher()
│   ├── ApplicationSettingsService.get_consumption_cfops()
│   └── XMLMatcher(...)
├── XMLImportService.ensure_estabelecimento()
├── XMLImportService.ensure_supplier()
├── get_order_by_cnpj_fornecedor()
│   ├── get_purchase_orders_page()
│   │   ├── mount_cnpj_fornecedor_url()
│   │   └── request_get_order_by_cnpj_fornecedor()
│   └── parser_x3_to_bpsnum()
└── XMLMatcher.match()
```

`get_order_by_cnpj_fornecedor()` percorre todas as páginas de `YVSPYT2`,
remove pedidos repetidos por `(fornecedor, pedido)` e interrompe quando não há
próximo cursor. O filtro de status aberto não é inventado porque essa
representação não expõe hoje um campo verificado para isso.

`XMLMatcher.match()`:

- filtra candidatos pelo mesmo fornecedor da nota;
- normaliza nota e linhas do pedido;
- compara valor total, itens, cobertura de linhas, data e descrição;
- calcula confiança e margem entre o primeiro e o segundo candidato;
- consulta as linhas de `YVSPYT5` por
  `XMLMatcher._normalizar_pedido()`;
- registra o diagnóstico de uso e consumo por pedido com
  `_log_pedido_consumption_diagnostic()`;
- retorna `TipoPedido.UNICO`, `DUVIDA` ou `NAO_ENCONTRADO`.

A associação automática não exige que o CFOP da NF-e seja igual ao CFOP do
pedido. Isso é intencional: a NF-e pode ter CFOPs diferentes entre linhas e
diferentes do pedido.

### 5.1.1 Evidência forte e margem entre candidatos

`XMLMatcher._score_candidates()` sempre ordena todos os candidatos antes da
decisão. A margem mínima não rejeita automaticamente um candidato apenas por
existir outro próximo:

- o melhor candidato precisa ter evidência forte;
- um concorrente próximo só cria ambiguidade real quando também possui
  evidência forte;
- candidatos objetivamente equivalentes continuam podendo ser escolhidos
  automaticamente;
- dois candidatos fortes com evidências diferentes exigem seleção manual.

Essa regra permite aproveitar uma correspondência de 96,9% quando o segundo
candidato não possui evidência equivalente, sem remover a proteção contra
ambiguidade real.

### 5.1.2 Regra financeira de uso e consumo

A classificação é feita para cada candidato usando os CFOPs das linhas reais do
pedido no X3. Para `USO_CONSUMO`, a pontuação não compara produtos
individualmente.

Regras:

1. mesmo fornecedor;
2. pelo menos uma linha com CFOP configurado como uso e consumo;
3. comparação do total da nota com o total do pedido;
4. `Decimal` normalizado em duas casas;
5. totais iguais resultam em 100% de compatibilidade financeira;
6. totais diferentes usam
   `1 - |diferença| / maior(total_nota, total_pedido)`;
7. descrição, código, quantidade e quantidade de linhas não são exigidos.

Quando dois ou mais pedidos de uso e consumo possuem exatamente 100% de
compatibilidade financeira, eles são considerados objetivamente equivalentes.
Não há margem mínima nem seleção manual nesse cenário: o primeiro colocado no
ranking determinístico existente é selecionado e o processamento continua.
O ranking ordena por score e, em caso de empate, pelo número do pedido.

### 5.2 Pedido único encontrado

Quando o resultado é `UNICO`, o job chama
`_validate_purchase_order()`:

```text
_validate_purchase_order()
├── XMLMatcher.match_itens()
├── XMLMatcher.classificar_uso_consumo()
├── se USO_CONSUMO:
│   ├── salva tipo_associacao
│   └── enfileira update_order
│       └── retorna sem exigir associação individual
├── match_xml_items_to_order()
├── PurchaseOrderService.save_purchase_order()
├── DivergenceEngine.evaluate_valor()
├── DivergenceEngine.evaluate_quantidade()
├── MatchResultService.save_match_result()
└── OutBoxService.create()
    ├── event_type = ensure_product_establishment, no uso e consumo
    └── event_type = receipt_created, no fluxo convencional
```

O vínculo global é uma atribuição exclusiva item XML × linha do X3. Se houver
ambiguidade, o tracking vai para `ORDER_SELECTION_PENDING` e nenhuma recepção é
enfileirada.

Essa associação individual só é obrigatória no fluxo convencional. Em uso e
consumo, o pedido é encaminhado para `update_order`, que substitui a linha
genérica pelos produtos reais e depois aciona YITF e recepção.

A classificação é calculada a partir de `ordered_results`, que são as linhas
reais do pedido no X3, e salva em `purchase_order.tipo_associacao`. O mesmo
resultado define `yitf_status=PENDING` nos itens de uso e consumo.

### 5.3 Caminho genérico declarado

`find_purchase_order()` ainda possui um branch para `TipoPedido.GENERICO` que
salva o vínculo e cria `update_order`. Entretanto, o `XMLMatcher.match()` atual
não retorna esse tipo. Portanto, o caminho efetivamente disponível para
atualizar toda a composição de um pedido é a ação manual
`UPDATE_ALL_ITEMS`, descrita na seção 5.5.

### 5.4 Seleção manual do pedido

Se o pedido é ambíguo ou não foi encontrado, o tracking fica em
`ORDER_SELECTION_PENDING` ou `ORDER_NOT_FOUND`.

As rotas usadas pela tela são:

- `GET /api/v1/xml/validacao/{xml_id}/purchase-orders`;
- `GET /api/v1/xml/validacao/{xml_id}/purchase-orders/{numero}/items`;
- `PUT /api/v1/xml/validacao/{xml_id}/purchase-orders/{numero}/item-associations`;
- `POST /api/v1/xml/action` com `SEARCH_MANUAL`.

`list_purchase_orders()` consulta `YVSPYT2`, pontua os candidatos com o matcher
e devolve compatibilidade e quantidade de itens associados.

`get_purchase_order_items()` consulta o resumo e as linhas do pedido. Ele chama
`XMLMatcher.assign_items()` para sugerir associações e
`MatchResultService.list_by_xml_import()` para carregar o que já foi salvo.

`save_item_associations()` valida fornecedor, exclusividade de item e de linha,
confirma que a linha pertence ao pedido e persiste com
`MatchResultService.save_manual_assignment()`.

`execute_action(..., SEARCH_MANUAL)`:

1. confirma fornecedor e itens do pedido;
2. classifica o pedido pelos CFOPs do X3;
3. no convencional, exige todos os itens associados e salvos;
4. no uso e consumo, não exige associação individual;
5. cria/atualiza `PurchaseOrderModel` com `was_created=False`;
6. marca `automatic_order_match_blocked=True`;
7. coloca o tracking em `ORDER_READY`;
8. cria o evento `validate_selected_purchase_order`.

O evento é processado por `validate_selected_purchase_order()`, que recupera as
associações salvas, consulta as linhas do X3 e chama o mesmo
`_validate_purchase_order()` do fluxo automático. Nesse ponto a classificação
de uso e consumo também é recalculada e persistida pelas linhas do pedido.

### 5.5 Atualização completa de um pedido existente

`POST /api/v1/xml/action` com `UPDATE_ALL_ITEMS` salva o vínculo local e cria o
evento `update_order`.

`app.workers.jobs.update_order()`:

```text
update_order()
├── XMLImportService.find_by_tracking_id()
├── _build_matcher()
├── XMLMatcher.match_itens()
├── XMLMatcher.classificar_uso_consumo()
├── process_item() para cada item
├── reconcile_order_lines()
├── SageX3SOAPHandler.add_item() / send_request()
├── _remove_order_lines()
│   └── SageX3RunHandler.set_field() / send_request()
├── MatchResultService.update_line_for_item()
└── OutBoxService.create()
    └── event_type = receipt_created
```

Antes de remover as linhas antigas, o job confirma que os novos itens existem,
que os totais coincidem e que a reconciliação não reutiliza a mesma linha. A
operação é preparada para retry e evita duplicar linhas.

### 5.5.1 Confirmação assíncrona da composição

Depois do YPOH, `update_order()` envia a inclusão uma única vez e consulta o
pedido com tentativas definidas em
`app/workers/constants.ORDER_CONFIRMATION_DELAYS_SECONDS`.

Em cada tentativa:

1. consulta novamente as linhas;
2. reconcilia por `ITMREF`, quantidade e preço com `Decimal`;
3. encerra imediatamente quando todas as linhas forem encontradas;
4. registra exatamente quais linhas estão ausentes ou divergentes;
5. aguarda o próximo intervalo quando a composição ainda estiver incompleta.

Timeout ou falha HTTP durante a consulta não autoriza uma nova inclusão. O job
falha com a exceção original preservada e, no retry do Outbox, consulta
primeiro o estado atual do pedido. Somente linhas ainda inexistentes são
enviadas novamente.

As linhas antigas continuam preservadas até a confirmação integral das novas
linhas. Uma falha de confirmação gera
`OrderItemConfirmationException`, com diagnóstico contendo:

- nota, NF e pedido;
- itens esperados;
- linhas retornadas pelo X3;
- itens confirmados e não confirmados;
- divergências de quantidade ou preço;
- mensagens e status funcional do SOAP;
- erros de comunicação das consultas.

### 5.6 Criação de um pedido novo

`POST /api/v1/xml/action` com `CREATE_ORDER`:

```text
execute_action(CREATE_ORDER)
├── valida que ainda não há pedido associado
├── valida que não há evento ativo de criação/recepção
├── marca tracking = PRODUCT_CREATE
└── OutBoxService.create()
    └── event_type = create_product
```

O evento `create_product` processa todos os itens em paralelo, limitados por
`AsyncLimiter`. Se qualquer item falhar, o job não cria o evento
`order_created`.

Depois, `order_created()`:

```text
order_created()
├── verifica se o pedido já foi criado em uma tentativa anterior
├── PurchaseOrderService.create_order()
│   ├── build_ypoh_object_xml()
│   ├── map_purchase_order_to_x3_xml()
│   ├── X3HttpClient.post()
│   ├── parser.extrair_pohnum()
│   └── parser.extrair_itens()
├── PurchaseOrderService.save_purchase_order()
├── PurchaseOrderService.update_lines()
└── OutBoxService.create()
    └── event_type = receipt_created
```

O pedido criado usa `operacao_fiscal = "133"` quando emitente e destinatário
estão na mesma UF e `"192"` quando estão em UFs diferentes.

Uma criação nova ainda não possui linhas históricas no X3 para classificar uso
e consumo. Por isso, esse caminho permanece convencional. O YITF é aplicável
quando há linhas de pedido existentes capazes de produzir a classificação.

## 6. Criação e localização de artigos

### 6.1 Fluxo real de `process_item()`

**Caminho de execução:**

```text
process_item()
├── MatchResultService.get_by_item()
│   └── reutiliza ITMREF persistido, quando existente
├── fetch_products()
│   └── PurchaseOrderService.fetch_products()
│       ├── mount_product_url()
│       ├── X3HttpClient.get()
│       └── parse_products_response()
│
├── artigo não encontrado
│   └── create_product()
│       └── PurchaseOrderService.create_product()
│           ├── clients.create_product()
│           │   ├── product_to_x3_param_xml()
│           │   └── X3HttpClient.post()  # YITM
│           ├── parser.get_itmref_from_soap()
│           └── MatchResultService.save_yitm_product()
│               └── persiste ITMREF e yitf_status
│
└── mount_match_extra()
    └── MatchResultService.save_match_result()
```

A consulta de artigo usa `ITMMASTER` com
`where=XQNCMCOD eq '<NCM>'`. Somente uma consulta concluída com lista vazia
retorna `None` e permite o YITM. Falhas HTTP, funcionais ou de interpretação
são propagadas para retry e nunca são tratadas como artigo inexistente.

`process_item()` registra falha e retorna `None`; o job que chamou o helper
detecta que a quantidade de resultados não corresponde à quantidade de itens e
interrompe o avanço do fluxo.

O `process_item()` não envia mais o YITF diretamente. Ele deixa cada item em
`PENDING` ou `NOT_REQUIRED`; o YITF é executado pelo job central
`ensure_product_establishment`, depois de o pedido estar completo e antes da
recepção.

### 6.2 YITM

`product_to_x3_param_xml()`:

- monta `mount_xml()` com `ElementTree`;
- usa os campos `TCLCOD`, `DES1AXX`, `ACCCOD`, `PLMITMREF`, `XQOICMSC`,
  `STU`, `PUU`, `SAU`, `SSU`, `EEU` e `XQNCMCOD`;
- usa `create_xml_envelope(..., public_name="YITM")`.

`clients.create_product()` envia ao endpoint configurado em
`settings.x3_base_send_url`. `get_itmref_from_soap()` lê primeiro o
`resultXml`; respostas com `status != 1` são rejeitadas. O fallback numérico
só é usado quando a resposta não declara status de falha.

### 6.3 YITF

O YITF só executa quando `purchase_order.tipo_associacao` é
`TipoAssociacao.USO_CONSUMO`.

**Caminho de execução:**

```text
jobs.ensure_product_establishment()
├── XMLImportService.find_outbox_by_id()
├── XMLMatcher.match_itens()
├── XMLMatcher.classificar_uso_consumo()
├── MatchResultService.list_by_xml_import()
├── agrupa itens por ITMREF
├── MatchResultService.update_yitf_status(PROCESSING)
├── PurchaseOrderService.ensure_product_in_establishment()
│   ├── clients.ensure_product_in_establishment()
│   ├── product_to_yitf_param_xml()
│   ├── X3HttpClient.post()
│   └── parser.parse_yitf_response()
├── MatchResultService.update_yitf_status(DONE)
└── OutBoxService.create(receipt_created)
```

Os itens com o mesmo `ITMREF` são agrupados, portanto o X3 recebe uma única
chamada para o artigo naquela execução. Itens já em `DONE` são ignorados.

Montagem:

```text
mapper.build_yitf_object_xml()
└── PARAM
    ├── FLD NAME="ITMREF"
    └── FLD NAME="STOFCY"

mapper.product_to_yitf_param_xml()
└── create_xml_envelope(public_name="YITF")
```

Dados:

| Campo | Origem |
|---|---|
| `ITMREF` | Resposta do YITM ou consulta `ITMMASTER` |
| `STOFCY` | `XMLImportModel.estabelecimento` |

O mapper rejeita `ITMREF` ou `STOFCY` vazio. O cliente reutiliza
`X3HttpClient.post()` e o endpoint SOAP já configurado.

`parse_yitf_response()`:

- aceita `status == "1"` como sucesso;
- reconhece `Ficha já existente` nas mensagens de `ITMFACILIT [ITF]`;
- exige que a chave `ITMREF STOFCY` retornada seja exatamente a enviada;
- rejeita ficha existente para outro artigo ou estabelecimento;
- rejeita mensagem genérica de duplicidade sem chave verificável;
- não trata erro genérico como sucesso;
- não aceita resposta SOAP inválida.

Falha do YITM impede o YITF. Falha do YITF marca os itens afetados como
`ERROR`, não cria `receipt_created` e deixa o evento seguir o retry normal. Em
um novo processamento, o `ITMREF` salvo em `ItemMatchResult` é reutilizado
antes de qualquer nova tentativa de YITM.

`receipt_created` possui uma segunda proteção: se o pedido é de uso e consumo e
algum item não está em `DONE`, a recepção não é enviada. O job coloca novamente
`ensure_product_establishment` no Outbox e registra o motivo.

Os logs incluem a descrição do artigo, `ITMREF`, `STOFCY`, status e mensagens.
Os payloads completos ficam em `x3_integration_log` por meio de
`record_x3_communication()`.

Quando um item fica em `ERROR`, a tela permite corrigir `ITMREF`, `STOFCY` e
descrição. A correção grava auditoria, mantém o item como `PENDING` e não chama
o ERP. O administrador precisa solicitar `Reprocessar etapa` depois da revisão.

### 6.4 Fluxo convencional versus uso e consumo

| Etapa | Convencional | Uso e consumo |
|---|---|---|
| Classificação | Linhas do pedido sem CFOP configurado | Pelo menos uma linha com CFOP configurado |
| Artigo existente | Reutiliza `ITMREF` | Reutiliza `ITMREF` e enfileira YITF |
| Artigo ausente | Envia YITM | Envia YITM, persiste `ITMREF` e enfileira YITF |
| Próxima etapa | Associação/recepção | Só avança após YITF confirmado |

## 7. Outbox e workers

### 7.1 Criação e consulta

Os eventos são criados com `OutboxService.create()` e o modelo
`OutboxEventCreate`. A tabela `outbox_events` guarda:

- `aggregate_type`, `aggregate_id` e `tracking_id`;
- `event_type` e `payload`;
- `group_key`, usada no limite de tentativas;
- `status`: `PENDING`, `ENQUEUED`, `PROCESSING`, `PROCESSED`, `FAILED` ou
  `ABANDONED`;
- `locked_by`, `locked_at` e `next_retry_at`;
- erro e horário de processamento.

O poller executa `app.workers.poller.check_outbox()` a cada 10 segundos. Ele:

1. chama `OutBoxEventRepository.reclaim_stuck_enqueued()`;
2. busca até 20 eventos `PENDING` com `get_pending()`;
3. converte `event_type` em `OutboxEventType`;
4. busca a configuração em `JOB_REGISTRY`;
5. faz `mark_enqueued()`;
6. faz commit antes de enfileirar;
7. chama `domain_queue.enqueue()`.

### 7.2 Execução e retry

`app.modules.outbox.decorators.outbox_job` cria sessão, cliente X3, serviço de
Outbox e contexto de diagnóstico. O wrapper:

1. carrega o evento;
2. ignora evento já processado;
3. marca `PROCESSING`;
4. carrega o tracking;
5. executa o job;
6. marca `PROCESSED` em sucesso;
7. em erro, cria um novo evento `PENDING` com a mesma `group_key`;
8. marca o evento atual `FAILED`;
9. quando o grupo atinge `POLLER_MAX_ATTEMPTS`, abandona o evento e marca o
   tracking como `ERROR`.

`Poller`/`RQ` e o decorator têm controles distintos:

- `app/workers/outbox_jobs.py` configura timeout de 900 segundos e retry RQ
  com `max=2` e intervalos de 30 e 120 segundos;
- `app.shared.constants.POLLER_MAX_ATTEMPTS` limita o grupo a 5 eventos;
- `app.shared.constants.POLLER_SAMPLE_RATE` é o intervalo de polling e o
  intervalo usado pelo decorator para o próximo retry;
- `app.shared.constants.OLDER_THAN_SECONDS` é 300 segundos para recuperar
  eventos presos.

`DefinitiveIntegrationException` interrompe o evento como `ABANDONED`, marca o
tracking como `ERROR` e não agenda retry automático. Erros comuns continuam
sujeitos ao retry.

### 7.3 Tabela de eventos

| Evento | Função executada | Próxima etapa |
|---|---|---|
| `find_purchase_order` | `jobs.find_purchase_order()` | `validate_selected_purchase_order`, `update_order`, `receipt_created` ou seleção manual |
| `validate_selected_purchase_order` | `jobs.validate_selected_purchase_order()` | `_validate_purchase_order()` e, se válido, `receipt_created` |
| `create_product` | `jobs.create_product()` | `order_created` ou erro |
| `order_created` | `jobs.order_created()` | `receipt_created` ou recuperação de recepção |
| `update_order` | `jobs.update_order()` | `ensure_product_establishment` ou `receipt_created` |
| `ensure_product_establishment` | `jobs.ensure_product_establishment()` | `receipt_created` após todos os itens em `DONE` |
| `receipt_created` | `jobs.receipt_created()` | `billing_created` ou conclusão no cartão |
| `billing_created` | `jobs.billing_created()` | Conclusão; não cria próximo evento |

O registro efetivo de jobs está em `JOB_REGISTRY`. O mapa `JOBS` em
`app/workers/__init__.py` é construído pelo nome das funções.

O payload dos eventos também aceita `requested_by`, `request_reason` e
`previous_event_id` para auditoria de reprocessamentos manuais. Em retry
automático, o payload original é preservado.

## 8. Recepção

### 8.1 Caminho de execução

```text
jobs.receipt_created()
├── relê status e pedido com lock
├── valida todos os itens YITF em DONE
│   └── se pendente/falho: enfileira ensure_product_establishment e retorna
├── ReceptionService.get_by_pohnum()
│   ├── mount_pohnum_url()
│   ├── X3HttpClient.get()
│   └── parse_pohnum_response()
├── ReceptionService.get_by_invoice_key()
│   ├── mount_pthnum_url()
│   └── parse_pthnum_response()
├── build_ypth_from_purchase_orders()
├── map_purchase_order_to_x3_xml(public_name="YPTH")
├── XMLImportService.create_receipt_in_x3()
├── extrair_pthnum_e_impostos_por_poplin()
├── XMLImportService.update_lines()
├── ReceptionService.create_reception()
└── OutBoxService.create()
    └── event_type = billing_created
```

Antes de criar, o job procura recepção pelo pedido e confirma que a recepção
encontrada corresponde à chave da NF-e. Se a chave já estiver cadastrada em
outra recepção, `_reconcile_duplicate_reception()` só aceita o resultado quando
recepção por pedido, recepção por chave, número da NF e pedido são compatíveis.

Em pedidos de uso e consumo, a recepção também exige todos os
`ItemMatchResult.yitf_status` em `DONE`. Essa verificação cobre eventos antigos,
reprocessamentos e chamadas manuais, mesmo que outro caminho tenha enfileirado
`receipt_created` cedo demais.

O YPTH usa:

- `PRHFCY`, `BPSNUM`, `RCPDAT`, `CODOPF`, `NUMNFE`, `SERNFE`, `CHAVENFE` e
  `CUR` no cabeçalho;
- `POHNUM`, `POPLIN`, CFOP, CSTs, origem, variação e `QTYUOM` nas linhas.

Quando há pagamento no cartão, `receipt_created()` define
`PROCESS_COMPLETED` e não cria faturamento.

## 9. Faturamento

**Caminho de execução:**

```text
jobs.billing_created()
├── BillingService.verify_billing()
│   ├── billing.integrations.x3.url.mount_pthnum_url()
│   ├── X3HttpClient.get()
│   └── parser_billing()
├── BillingService.save_billing()                  # se já existe no X3
├── BillingService.create_billing()                # se ainda não existe
│   ├── build_ypih_from_invoice()
│   ├── map_purchase_order_to_x3_xml(public_name="YPIH")
│   ├── X3HttpClient.post()
│   └── extrair_codigo_faturamento()
├── BillingService.save_billing()
├── SageX3ValidateInvoiceHandler.set_field("FATCOMPRA")
├── SageX3ValidateInvoiceHandler.send_request()
│   └── X3HttpClient.post_run()
└── tracking.status = PROCESS_COMPLETED
```

O YPTH é consultado em `YVSPYT7*` pelo código da recepção. O YPIH usa o código
da recepção, o estabelecimento, o fornecedor, a operação fiscal e os dados
fiscais de cada item. O comando `YVALIDFAT` recebe o número do faturamento em
`FATCOMPRA`.

## 10. Integrações com o Sage X3

Há dois tipos de chamada:

- SOAP de gravação/processamento, por `X3HttpClient.post()` ou
  `X3HttpClient.post_run()`;
- HTTP GET de consulta às representações, por `X3HttpClient.get()`.

### 10.1 Representações SOAP

| Representação | Montagem | Envio | Interpretação | Uso |
|---|---|---|---|---|
| `YITM` | `purchase_order.integrations.x3.mapper.product_to_x3_param_xml()` | `clients.create_product()` | `parser.get_itmref_from_soap()` | Cria artigo |
| `YITF` | `mapper.product_to_yitf_param_xml()` | `clients.ensure_product_in_establishment()` | `parser.parse_yitf_response()` | Associa artigo ao estabelecimento |
| `YPOH` | `mapper.build_ypoh_object_xml()` e `map_purchase_order_to_x3_xml()` | `PurchaseOrderService.create_order()` | `extrair_pohnum()` e `extrair_itens()` | Cria pedido |
| `YPTH` | `xml_import.integrations.x3.mapper.build_ypth_from_purchase_orders()` | `XMLImportService.create_receipt_in_x3()` | `extrair_pthnum_e_impostos_por_poplin()` | Cria recepção |
| `YPIH` | `billing.integrations.x3.mapper.build_ypih_from_invoice()` | `BillingService.create_billing()` | `extrair_codigo_faturamento()` | Cria faturamento |
| `YBPS` | `supplier.integrations.x3.mapper.parse_xml_supplier()` | `supplier.client.create_supplier()` | `extrair_campos_resposta()` | Cria fornecedor |
| `YPOH` modify | `change.integrations.x3.mapper.SageX3SOAPHandler` | `SageX3SOAPHandler.send_request()` | resposta SOAP | Atualiza pedido existente |
| `YEXCENCPOH` | `change.integrations.x3.mapper.SageX3RunHandler` | `SageX3RunHandler.send_request()` | `extract_statret_msgret()` | Remove linha do pedido |
| `YVALIDFAT` | `change.integrations.x3.mapper.SageX3ValidateInvoiceHandler` | `SageX3ValidateInvoiceHandler.send_request()` | `extract_statret_msgret()` | Valida faturamento no Sage IVA |
| `YGERAPEDC` | `purchase_order.mapper.build_ygerapedc_object_xml()` | Não há chamada ativa localizada | Não há chamada ativa localizada | Código de mapeamento não usado pelo fluxo atual |

O `change.integrations.x3.mapper` contém a implementação efetivamente usada
para adicionar e remover linhas. O `build_ypih_from_invoice()` existente em
`purchase_order/integrations/x3/mapper.py` não é o usado pelo job de
faturamento atual; a manutenção desse fluxo deve começar pelo mapper de
`billing/`.

### 10.2 Consultas HTTP

| Representação | URL/função | Parser | Uso |
|---|---|---|---|
| `YVSPYT1` | `mount_supplier_url()` / `fetch_suppliers_client()` | `parser_suppliers_name_response()` | Consulta fornecedor por CNPJ |
| `YVSPYT2` | `mount_cnpj_fornecedor_url()` / `get_purchase_orders_page()` | `parser_x3_to_bpsnum()` | Lista pedidos do fornecedor |
| `YVSPYT5` | `mount_pohnum_url()` / `get_order_by_order_number()` | `parser_x3_to_product()` | Consulta linhas do pedido |
| `YVSPYT8` | `find_estabelecimento()` | `parser_estabelecimento()` | Consulta estabelecimento por CNPJ |
| `YVSPYT3` | `reception.urls.mount_pohnum_url()` / `get_pohnum()` | `parse_pohnum_response()` | Consulta recepção por pedido |
| `YVSPYT4` | `reception.urls.mount_pthnum_url()` / `get_reception_by_invoice_key()` | `parse_pthnum_response()` | Consulta recepção por chave da NF-e |
| `YVSPYT7` | `billing.url.mount_pthnum_url()` / `verify_billing()` | `parser_billing()` | Consulta faturamento pela recepção |

As consultas de pedido em `YVSPYT2` e `YVSPYT5` são as fontes reais dos CFOPs
usados para classificar uso e consumo.

### 10.3 Configuração e monitoramento

As URLs base e o endpoint SOAP ficam em `app/core/config.py`. O ambiente SOAP
atual é `WSPOOLHOM`. O cliente usa autenticação básica de
`USERX3/PASSWORDX3`, timeout e política de retry.

`X3HttpClient` chama `record_x3_communication()` antes de relançar uma falha de
HTTP e depois de uma resposta bem-sucedida. O histórico pode ser consultado por:

- `GET /api/v1/x3-integrations`;
- `GET /api/v1/x3-integrations/tracking/{tracking_id}`;
- tela `/monitoramento-x3`.

Todas as rotas de dados do monitoramento, inclusive listagem e consulta por
tracking, exigem `X-Monitor-Token`, comparado com
`X3_MONITOR_ACCESS_TOKEN`.

O diagnóstico persiste:

- formato da requisição e da resposta (`xml`, `json` ou `text`);
- sucesso HTTP;
- sucesso funcional;
- evento Outbox de origem.

`integration_monitoring.content.analyze_communication_result()` interpreta
`status` SOAP, `STATRET` e JSON. Uma resposta SOAP HTTP 200 com `status=0` é
apresentada como falha funcional.

A listagem usa `limit` e `offset`, informa total e páginas e aceita 10, 25, 50
ou 100 registros por página. O frontend formata XML e JSON, mantém o código
técnico e permite alternar para o conteúdo original.

O download pode baixar `request`, `response` ou ambos. O conteúdo individual é
preservado sem conversão e usa MIME/extensão reais:

- XML: `application/xml`, `.xml`;
- JSON: `application/json`, `.json`;
- texto: `text/plain`, `.txt`.

Descrições são contextuais:

- `YPOH` em `order_created`: criação do pedido;
- `YPOH` em `update_order`: atualização da composição do pedido;
- `YVALIDFAT` em `billing_created`: validação do faturamento no Sage IVA,
  dentro da finalização da nota fiscal.

## 11. Rastreamento de uma nota

O identificador de negócio é `DocumentTrackingModel.tracking_code`. O ID
interno é `DocumentTrackingModel.id`, também usado como `tracking_id` no XML,
no pedido, no Outbox e no log de integração.

Para rastrear:

1. localize a nota em `GET /api/v1/xml/list`;
2. use o ID interno em `GET /api/v1/xml/validacao/{id}`;
3. consulte a linha do tempo retornada por `build_tracking_timeline()`;
4. consulte os eventos de `outbox_events` por `tracking_id`;
5. consulte as chamadas com
   `GET /api/v1/x3-integrations/tracking/{tracking_id}`;
6. abra o detalhe de uma chamada para ver o `request_payload` e o
   `response_payload`.

O `outbox_job` inicia o contexto de diagnóstico com `tracking_id`,
`outbox_event_id` e `event_type`. Quando o pedido já está carregado, adiciona
`order_number`. Por isso, cada chamada YITM, YITF, YPTH, YPIH ou consulta pode
ser correlacionada ao evento responsável.

## 11.1 Reprocessamento e escolha da próxima etapa

A tela de validação recebe de `build_processing_flow()` o fluxo detalhado e de
`build_available_actions()` as próximas ações permitidas.

Endpoints administrativos:

- `POST /api/v1/xml/validacao/{xml_id}/reprocess`;
- `POST /api/v1/xml/validacao/{xml_id}/advance`.

Ambos exigem `X-Monitor-Token` e um `requested_by`.

O reprocessamento:

1. localiza um evento `FAILED` ou `ABANDONED`;
2. recusa eventos concluídos ou com outro processamento ativo;
3. restaura o status mínimo exigido pelo job;
4. copia o payload original;
5. cria uma nova `group_key` manual para não herdar o limite do grupo antigo;
6. grava solicitante, motivo e evento anterior no payload;
7. enfileira uma nova execução normal pelo Outbox.

A escolha da próxima etapa só aceita transições devolvidas pelo estado real:

- YITF enquanto existir artigo pendente;
- recepção quando o pedido e os pré-requisitos YITF estiverem confirmados;
- faturamento quando existir recepção e o pagamento não for no cartão.

O backend consulta novamente os pré-requisitos. A interface não altera
status para simular uma operação: o job correspondente precisa executar e
confirmar no Sage X3.

## 11.2 Gestão da credencial administrativa

`app/static/js/admin_token.js` centraliza o token usado pelo monitoramento e
pelas operações administrativas da validação.

- primeiro acesso abre um diálogo integrado com campo `password`;
- o token permanece somente em `sessionStorage`;
- é possível substituir ou remover o token pela interface;
- HTTP 403 remove a credencial, abre novo diálogo e permite uma única nova
  tentativa;
- HTTP 503 é exibido como servidor sem token configurado, sem solicitar uma
  credencial inválida;
- não há `window.prompt()` nem loop automático de requisições.

## 11.3 Visualização e edição dos dados da NF-e

`GET /api/v1/xml/validacao/{id}` devolve todos os itens, totais, IDs e a data
ISO usada na edição. O card **Dados do XML** mostra cabeçalho, valores e a
tabela completa de itens.

`PUT /api/v1/xml/validacao/{id}/data` exige token administrativo e aceita:

- número, série, data de emissão, fornecedor, CNPJ e total da nota;
- código, descrição, quantidade, unidade, preço, total e CFOP dos itens.

A chave da NF-e não integra o contrato e permanece imutável.

Validações:

- quantidades e valores não negativos;
- CNPJ com 11 ou 14 dígitos;
- CFOP com quatro dígitos;
- `quantidade × valor unitário = total do item`;
- soma dos itens igual ao total da nota;
- bloqueio com evento ativo ou nota já recebida/faturada.

Se o CNPJ mudar, o fornecedor é consultado novamente no X3. A edição é recusada
quando não existe fornecedor correspondente, evitando reutilizar o código do
CNPJ anterior.

Associações locais afetadas são invalidadas. A nota volta para `PENDENTE` e o
backend agenda `find_purchase_order`, `validate_selected_purchase_order` ou
`update_order`, conforme o pedido e sua classificação.

`xml_import_change` registra nota, tracking, responsável, motivo, data, campos
alterados e valores antigos/novos. O XML recebido não é reescrito.

## 12. Diagramas

### 12.1 Arquitetura geral

```mermaid
flowchart LR
    UI[Navegador] --> API[FastAPI]
    API --> PG[(PostgreSQL)]
    API --> OB[(outbox_events)]
    POLLER[Poller] --> OB
    POLLER --> REDIS[(Redis / RQ)]
    REDIS --> WORKERS[Workers]
    WORKERS --> JOBS[Jobs de domínio]
    WORKERS --> PG
    JOBS --> X3[Sage X3]
    JOBS --> OB
    X3 --> MON[(x3_integration_log)]
```

### 12.2 Ciclo completo da NF-e

```mermaid
flowchart TD
    A[Upload NF-e] --> B[Parser NFe55]
    B --> C[Tracking + XML + itens]
    C --> D[Evento find_purchase_order]
    D --> E[Estabelecimento e fornecedor]
    E --> F[Pedido encontrado?]
    F -- Único --> G[Validar e associar itens]
    F -- Ambíguo --> I[Seleção manual]
    F -- Não encontrado --> J[Criar novo pedido]
    I --> K[validate_selected_purchase_order]
    K --> G
    H[Ação UPDATE_ALL_ITEMS] --> L[Evento update_order]
    J --> M[create_product]
    M --> N[order_created]
    G --> Y{Uso e consumo?}
    L --> Y
    N --> O[receipt_created]
    Y -- Sim --> Z[ensure_product_establishment]
    Y -- Não --> O
    Z --> O
    O --> P[Recepção no X3]
    P --> Q[Pagamento no cartão?]
    Q -- Sim --> R[PROCESS_COMPLETED]
    Q -- Não --> S[billing_created]
    S --> T[YPIH + YVALIDFAT]
    T --> R
```

### 12.3 Criação de artigos

```mermaid
flowchart TD
    A[process_item] --> A1{ITMREF já persistido?}
    A1 -- Sim --> G[reutiliza artigo]
    A1 -- Não --> B[Consultar ITMMASTER por NCM]
    B --> C{Artigo encontrado?}
    C -- Não --> D[YITM]
    D --> E{ITMREF válido?}
    E -- Não --> F[Falha; não chamar YITF]
    E -- Sim --> P[Persistir ITMREF + status YITF]
    C -- Sim --> G
    G --> P
    P --> H[Salvar associação do item]
    H --> I{Uso e consumo?}
    I -- Não --> J[receipt_created]
    I -- Sim --> K[ensure_product_establishment]
    K --> L[YITF com ITMREF + STOFCY]
    L --> M{Confirmado ou já cadastrado?}
    M -- Não --> N[ERROR; retry sem novo YITM]
    M -- Sim --> O[receipt_created]
```

### 12.4 Outbox e workers

```mermaid
sequenceDiagram
    participant API
    participant DB as PostgreSQL
    participant Poller
    participant Redis
    participant Worker
    participant X3

    API->>DB: cria outbox_event PENDING
    Poller->>DB: busca e claim
    Poller->>DB: status ENQUEUED + commit
    Poller->>Redis: enqueue job
    Redis->>Worker: executa job(event_id)
    Worker->>DB: status PROCESSING
    Worker->>X3: chamadas HTTP/SOAP
    Worker->>DB: PROCESSED ou FAILED/ABANDONED
    Worker->>DB: cria próximo evento PENDING
```

### 12.5 Convencional versus uso e consumo

```mermaid
flowchart LR
    subgraph C[Convencional]
        C1[Linhas do pedido sem CFOP configurado]
        C2[Artigo existente ou YITM]
        C3[Próxima etapa]
        C1 --> C2 --> C3
    end

    subgraph U[Uso e consumo]
        U1[Linha do pedido com CFOP configurado]
        U2[Artigo existente ou YITM]
        U3[YITF ITMREF + STOFCY]
        U4[Próxima etapa após confirmação]
        U1 --> U2 --> U3 --> U4
    end
```

## 13. Onde alterar cada funcionalidade

| Preciso alterar... | Arquivo | Função principal |
|---|---|---|
| Upload e entrada da NF-e | `app/modules/xml_import/api.py` | `import_xml()` |
| Como o XML da NF-e é interpretado | `app/modules/xml_import/handlers/nfe/handler.py` | `NFe55.extract()` |
| Seleção do handler de XML | `app/modules/xml_import/handlers/factory.py` | `XMLHandlerFactory.get_handler()` |
| Campos e validação do XML extraído | `app/modules/xml_import/schemas/nfe_55_schema.py` | `NFeSchema.from_extracted_data()` |
| Como o estabelecimento é encontrado | `app/modules/xml_import/service.py` | `ensure_estabelecimento()` |
| Como o fornecedor é encontrado/criado | `app/modules/xml_import/service.py` | `ensure_supplier()` |
| Como pedidos do fornecedor são consultados | `app/modules/xml_import/integrations/x3/http/query.py` | `get_order_by_cnpj_fornecedor()` |
| Como as linhas do pedido são consultadas | `app/modules/xml_import/integrations/x3/http/query.py` | `get_order_by_order_number()` |
| Como pedidos são pontuados | `app/modules/xml_import/service.py` | `XMLMatcher.match()` e `_score_candidates()` |
| Como itens XML e X3 são associados | `app/modules/xml_import/service.py` | `XMLMatcher.assign_items()` |
| Como a classificação de uso e consumo é decidida | `app/modules/xml_import/service.py` | `XMLMatcher.classificar_uso_consumo()` |
| Como a pontuação financeira de uso e consumo funciona | `app/modules/xml_import/service.py` | `_score_financeiro_uso_consumo()` |
| Como os CFOPs de uso e consumo são configurados | `app/modules/application_settings/service.py` | `update_consumption_cfops()` |
| Como editar dados do XML | `app/modules/xml_import/api.py` | `update_xml_data()` |
| Como editar dados de YITF com erro | `app/modules/xml_import/api.py` | `correct_yitf_data()` |
| Como auditar alterações administrativas | `app/modules/xml_import/repository.py` | `create_change_audit()` |
| Como o artigo é localizado | `app/workers/helper.py` | `fetch_products()` |
| Como o artigo é criado | `app/modules/purchase_order/service.py` | `PurchaseOrderService.create_product()` |
| Como o YITM é montado | `app/modules/purchase_order/integrations/x3/mapper.py` | `product_to_x3_param_xml()` |
| Como o YITF é montado | `app/modules/purchase_order/integrations/x3/mapper.py` | `product_to_yitf_param_xml()` |
| Como a resposta do YITF é interpretada | `app/modules/purchase_order/integrations/x3/parser.py` | `parse_yitf_response()` |
| Como o artigo é associado ao estabelecimento | `app/modules/purchase_order/service.py` | `ensure_product_in_establishment()` |
| Como garantir YITF antes da recepção | `app/workers/jobs.py` | `ensure_product_establishment()` e guarda em `receipt_created()` |
| Como persistir/reutilizar o ITMREF | `app/modules/xml_import/repository.py` | `save_yitm_product()` e `get_by_item()` |
| Como montar o fluxo visual da nota | `app/modules/tracking/service.py` | `build_processing_flow()` |
| Como listar próximas etapas permitidas | `app/modules/tracking/service.py` | `build_available_actions()` |
| Como reprocessar uma etapa | `app/modules/xml_import/api.py` | `reprocess_flow()` |
| Como iniciar uma etapa manualmente | `app/modules/xml_import/api.py` | `advance_flow()` |
| Como um pedido é criado | `app/modules/purchase_order/service.py` | `create_order()` |
| Como o YPOH é montado | `app/modules/purchase_order/integrations/x3/mapper.py` | `build_ypoh_object_xml()` |
| Como um pedido é atualizado | `app/workers/jobs.py` | `update_order()` |
| Como aguardar/confirmar linhas incluídas no X3 | `app/workers/jobs.py` | `_confirm_order_composition()` |
| Como diagnosticar linhas esperadas e retornadas | `app/workers/helper.py` | `reconcile_order_lines_detailed()` |
| Como linhas antigas são removidas | `app/workers/jobs.py` | `_remove_order_lines()` |
| Como um item é preparado | `app/workers/helper.py` | `process_item()` |
| Como a recepção é consultada | `app/modules/reception/service.py` | `get_by_pohnum()` |
| Como a recepção é montada | `app/modules/xml_import/integrations/x3/mapper.py` | `build_ypth_from_purchase_orders()` |
| Como a recepção é criada | `app/workers/jobs.py` | `receipt_created()` |
| Como o faturamento é consultado/criado | `app/modules/billing/service.py` | `verify_billing()` e `create_billing()` |
| Como o YPIH é montado | `app/modules/billing/integrations/x3/mapper.py` | `build_ypih_from_invoice()` |
| Como o Sage IVA é acionado | `app/workers/jobs.py` | `billing_created()` |
| Como eventos são criados | `app/modules/outbox/service.py` | `OutBoxService.create()` |
| Como eventos são recuperados | `app/modules/outbox/repository.py` | `get_pending()` e `mark_enqueued()` |
| Como falhas e retries funcionam | `app/modules/outbox/decorators.py` | `outbox_job()` |
| Como configurar retry/timeout | `app/workers/outbox_jobs.py` | `JOB_REGISTRY` |
| Como o poller escolhe o evento | `app/workers/poller.py` | `_pick_job_by_event_type()` |
| Como a linha do tempo é montada | `app/modules/tracking/service.py` | `build_tracking_timeline()` |
| Como o status aparece na interface | `app/core/enums/xml_import_status.py` | `resolve_front_status()` |
| Como registrar/consultar chamadas X3 | `app/core/integrations/x3.py` e `app/modules/integration_monitoring/` | `X3HttpClient` e `X3IntegrationService` |
| Como identificar XML, JSON ou texto | `app/modules/integration_monitoring/content.py` | `detect_content_format()` |
| Como separar sucesso HTTP de funcional | `app/modules/integration_monitoring/content.py` | `analyze_communication_result()` |
| Como alterar descrições de operações X3 | `app/modules/integration_monitoring/service.py` | `OPERATION_LABELS` e `_operation_context()` |
| Como o token administrativo é gerenciado | `app/static/js/admin_token.js` | `AdminToken` |
| Como o download escolhe MIME/extensão | `app/modules/integration_monitoring/api.py` | `download_integration()` |

## 14. Testes

Os testes do YITF ficam em `test/test_yitf_integration.py` e cobrem:

- montagem estruturada do objectXml e do envelope;
- preenchimento dinâmico de `ITMREF` e `STOFCY`;
- rejeição de valores vazios;
- extração do `ITMREF` do YITM;
- rejeição de YITM sem código e sem sucesso;
- YITM antes de YITF;
- ausência de YITF no fluxo convencional;
- falha do YITM e falha do YITF;
- artigo existente, retry e prevenção de YITM duplicado;
- resposta de artigo já cadastrado no estabelecimento;
- classificação pelos CFOPs do pedido.

Outros testes relevantes:

- `test/test_manual_flow_operations.py`: YITF antes da recepção,
  reprocessamento auditado e bloqueio de avanço sem pré-requisito;
- `test/test_integration_monitoring.py`: SOAP HTTP 200 com `status=0`,
  identificação de XML/JSON/texto, paginação e proteção das rotas;
- `test/test_xml.py`: mensagem simples para XML duplicado.
- `test/test_xml_editing.py`: edição, auditoria, bloqueio com processamento
  ativo, inconsistência de totais e correção de YITF.
- `test/test_purchase_order_selection.py`: margem com evidência forte,
  concorrente fraco, ambiguidade real e ranking global.
- `test/test_consumption_cfops.py`: regra financeira, totais iguais/diferentes,
  empate de 100% e encaminhamento para `update_order`.

Comandos úteis:

```bash
uv run pytest -q test/test_yitf_integration.py
uv run pytest -q
uv run alembic upgrade head
```

## 15. Pontos que exigem validação no Sage X3 real

1. Confirmar o texto exato retornado pelo YITF quando o artigo já está
   cadastrado no estabelecimento. O parser aceita apenas mensagens que citam
   explicitamente existência e estabelecimento/local.
2. Confirmar se todos os ambientes do X3 retornam `status="1"` em sucesso de
   YITF.
3. Confirmar o comportamento do YITF para artigos cujo cadastro geral existe
   mas cujo cadastro no estabelecimento ainda é necessário.
4. Validar no ambiente real que a consulta posterior ao YITM encontra o artigo
   recém-criado antes de um retry.
5. Confirmar a semântica de CFOP de uma linha de pedido que tenha mais de um
   valor aplicável durante atualização de composição.
6. Um pedido novo criado a partir da NF-e não possui linhas históricas no X3
   para determinar uso e consumo; o fluxo atual o mantém convencional. Se o
   negócio exigir YITF nesse caminho, será necessário definir uma fonte de
   classificação aprovada antes da criação das linhas.

Esses pontos não devem ser resolvidos por inferência no CFOP da NF-e.
