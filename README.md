# Diatom NF

Sistema para recebimento, leitura, validação e processamento de XMLs de NF-e contra o ERP Sage X3.

O projeto recebe XMLs de nota fiscal, extrai os dados fiscais, consulta/cadastra fornecedor no X3, tenta localizar o pedido de compra correspondente, valida divergências de valor e quantidade, cria produtos ou pedidos quando necessário, cria recepção, cria faturamento e expõe telas para acompanhamento do processo.

Para o mapa completo de arquivos, funções, eventos Outbox, integrações com o
Sage X3 e recepção/faturamento, consulte
[`docs/FLUXO_COMPLETO.md`](docs/FLUXO_COMPLETO.md).

## Principais recursos

- Upload de XMLs de NF-e modelo 55.
- Tela de listagem das notas recebidas.
- Tela de validação XML x Pedido ERP.
- Integração com Sage X3 via HTTP e SOAP.
- Busca e criação automática de fornecedores.
- Matching de XML com pedido de compra usando regras de valor, data, fornecedor, itens, similaridade textual e embeddings.
- Detecção de divergências de valor e quantidade.
- Criação automática de produto, pedido, recepção e faturamento.
- Pipeline assíncrono com Outbox, Redis e RQ.
- Workers escaláveis para processar mais eventos em paralelo.
- Retry, backoff e recuperação de eventos presos no Outbox.

## Stack

- Python 3.14
- FastAPI
- SQLAlchemy Async
- PostgreSQL
- Redis
- RQ
- Nginx
- Alembic
- Docker Compose
- uv
- httpx
- lxml
- Loguru
- RapidFuzz
- sentence-transformers

## Como o projeto funciona

O fluxo principal começa no upload do XML:

1. O usuário envia um XML pela tela `/upload` ou pela API `POST /api/v1/xml/import`.
2. A API valida se o arquivo é XML e se é uma NF-e modelo 55.
3. O parser extrai dados da nota, como chave, número, série, emitente, destinatário, valor total e itens.
4. A nota e seus itens são salvos no PostgreSQL.
5. Um evento é gravado na tabela de Outbox.
6. O `poller` busca eventos pendentes no Outbox e enfileira jobs no Redis/RQ.
7. Um ou mais `rq-worker` processam os jobs da fila `domain`.
8. O worker identifica o estabelecimento do destinatário no X3.
9. O worker procura o fornecedor no X3 pelo CNPJ.
10. Se o fornecedor não existir, tenta cadastrá-lo usando dados da Receita/CNPJ.
11. Os jobs executam as demais integrações com o X3 e atualizam o status do processamento.
12. A tela principal e a tela de validação consultam a API para mostrar o andamento.

Quando o matcher não identifica um único pedido com confiança suficiente, o
processamento é interrompido em `ORDER_SELECTION_PENDING`. A tela de validação
lista os pedidos do fornecedor com paginação por cursor e exige confirmação
explícita antes de enfileirar a validação do pedido escolhido.

Fluxo simplificado:

```text
Upload XML
  -> FastAPI
  -> Parser NF-e 55
  -> PostgreSQL
  -> Outbox
  -> Poller
  -> Redis / RQ
  -> Workers
  -> Sage X3
  -> Status para UI
```

## Pipeline de jobs

Os eventos assíncronos ficam em `outbox_events` e são processados pelos workers.

Eventos principais:

- `find_purchase_order`: procura pedido de compra no X3 e valida os itens da NF.
- `update_order`: substitui toda a composição de um pedido existente pela ação
  manual `UPDATE_ALL_ITEMS`.
- `create_product`: cria produtos no X3 quando não existe pedido compatível.
- `order_created`: cria pedido de compra no X3.
- `ensure_product_establishment`: executa o YITF e bloqueia a recepção até
  todos os artigos estarem confirmados no estabelecimento.
- `receipt_created`: cria ou localiza a recepção no X3.
- `billing_created`: cria ou localiza o faturamento no X3 e envia validação Sage IVA.

Quando a nota é marcada como paga no cartão de crédito, o fluxo encerra após a recepção, sem criar faturamento.

## Arquitetura

Componentes principais:

- `nginx`: proxy reverso público na porta 80.
- `api`: aplicação FastAPI, telas HTML e endpoints REST.
- `postgres`: banco de dados da aplicação.
- `redis`: broker usado pelo RQ.
- `poller`: processo que lê o Outbox e envia jobs para a fila.
- `rq-worker`: processo que consome jobs da fila `domain`.

No Docker Compose, todos os serviços usam a mesma imagem `diatom-nf:latest`. A API constrói a imagem, e os workers reutilizam essa imagem.

## Estrutura do projeto

```text
.
├── main.py                         # Criação da aplicação FastAPI
├── docker-compose.yml              # API, worker, poller, Postgres e Redis
├── Dockerfile                      # Imagem da aplicação
├── pyproject.toml                  # Dependências e tarefas
├── alembic/                        # Migrações de banco
├── app/
│   ├── api/                        # Registro de rotas
│   ├── core/                       # Configuração, logging, integrações base
│   ├── db/                         # Engine, sessão e init do banco
│   ├── modules/
│   │   ├── xml_import/             # Upload, parser, validação e persistência do XML
│   │   ├── tracking/               # Status e acompanhamento do documento
│   │   ├── outbox/                 # Eventos assíncronos
│   │   ├── purchase_order/         # Pedido de compra e produtos
│   │   ├── reception/              # Recepção no X3
│   │   ├── billing/                # Faturamento no X3
│   │   └── supplier/               # Fornecedor no X3
│   ├── static/                     # JS e CSS das telas
│   ├── templates/                  # Telas HTML
│   └── workers/                    # Poller, fila e jobs RQ
└── test/                           # Testes
```

## Variáveis de ambiente

A aplicação lê variáveis de ambiente e também carrega `.env`.

Obrigatórias:

```env
DATABASE_URI=postgresql+asyncpg://postgres:postgres@localhost:5433/app
REDIS_DSN=redis://localhost:6379/0
USERX3=usuario_x3
PASSWORDX3=senha_x3
```

No Docker Compose, `DATABASE_URI` e `REDIS_DSN` já são sobrescritas para apontar para os containers `postgres` e `redis`. O `.env` precisa fornecer, no mínimo, as credenciais do X3.

URLs do X3 têm valores padrão em `app/core/config.py`, mas podem ser ajustadas no código/configuração caso o ambiente mude.

## Rodando com Docker Compose

Suba as migrações, API, Postgres, Redis, poller e um worker:

```bash
docker compose up -d --build
```

O serviço `migrate` executa `alembic upgrade head` uma única vez e encerra. A
API, o worker e o poller só iniciam depois que ele termina com sucesso.

Acesse:

- Aplicação: `http://localhost`
- Upload de XMLs: `http://localhost/upload`
- Documentação da API: `http://localhost/docs`

Para acompanhar logs:

```bash
docker compose logs -f migrate api rq-worker poller
```

Para parar os containers:

```bash
docker compose down
```

Para parar e remover também os volumes de Postgres e Redis:

```bash
docker compose down -v
```

## Subindo mais workers

O serviço `rq-worker` pode ser escalado pelo Docker Compose:

```bash
docker compose up -d --build --scale rq-worker=3
```

Nesse exemplo, o Compose sobe `3` containers de worker consumindo a mesma fila `domain` no Redis.

Mantenha apenas um `poller` por padrão. O worker pode ser escalado com segurança operacional maior porque ele consome jobs já enfileirados; o poller é quem faz a ponte entre Outbox e fila.

## Rodando localmente sem container da API

Use este caminho quando quiser desenvolver a aplicação localmente, mas mantendo Postgres e Redis em containers.

Suba apenas a infraestrutura:

```bash
docker compose up -d postgres redis
```

Instale as dependências:

```bash
uv sync
```

Rode as migrações:

```bash
uv run alembic upgrade head
```

Configure o `.env` apontando para os serviços locais:

```env
DATABASE_URI=postgresql+asyncpg://postgres:postgres@localhost:5433/app
REDIS_DSN=redis://localhost:6379/0
USERX3=usuario_x3
PASSWORDX3=senha_x3
```

Em terminais separados, execute:

```bash
uv run fastapi dev main.py
```

```bash
uv run python -m app.workers.poller
```

```bash
uv run python -m app.workers.worker
```

Também existem tarefas no `pyproject.toml`:

```bash
uv run task dev
uv run task poller
uv run task check
uv run task format
```

## Banco de dados

O schema é versionado exclusivamente pelo Alembic. No Docker Compose, o serviço
one-shot `migrate` aplica as revisões antes de iniciar os serviços de aplicação:

```bash
docker compose up migrate
```

O `alembic/env.py` lê `DATABASE_URI` e converte `postgresql+asyncpg` para o driver
síncrono `postgresql+psycopg2` usado pelo Alembic. Fora do Compose, a mesma
variável pode ser usada diretamente:

```bash
uv run alembic upgrade head
```

## Endpoints principais

Telas:

- `GET /`: lista de XMLs recebidos.
- `GET /upload`: tela de upload.
- `GET /validacao?id=<id>`: tela de validação de uma nota.

API:

- `GET /api/v1/xml/list`: lista XMLs/tracking.
- `POST /api/v1/xml/import`: importa um XML.
- `GET /api/v1/xml/validacao/{xml_id}`: retorna dados para validação XML x ERP.
- `GET /api/v1/xml/validacao/{xml_id}/purchase-orders`: lista pedidos para seleção manual, com `page_size` de 1 a 50.
- `POST /api/v1/xml/action`: executa ações manuais de validação.

O limite padrão de confiança automática é 90%, com margem mínima de 10% sobre o
segundo candidato. Esses valores podem ser configurados por
`XML_MATCH_CONFIDENCE_THRESHOLD` e `XML_MATCH_MIN_MARGIN`. O tamanho padrão e o
limite máximo da listagem são configuráveis por `PURCHASE_ORDER_PAGE_SIZE` e
`PURCHASE_ORDER_MAX_PAGE_SIZE`.

A representação `YVSPYT2` usada pelo projeto não expõe hoje um campo de
situação que permita afirmar, sem suposição, que o pedido está aberto. A
listagem por isso representa os pedidos disponíveis retornados por essa
representação para o fornecedor; um filtro de abertura exige que a equipe do X3
confirme o campo e seus valores reais.

Exemplo de upload via `curl`:

```bash
curl -X POST http://localhost/api/v1/xml/import \
  -F "file=@nota.xml" \
  -F "pago_cartao_credito=false"
```

## Testes e qualidade

Para rodar testes:

```bash
uv run pytest
```

Para lint com correções automáticas:

```bash
uv run task check
```

Para formatar:

```bash
uv run task format
```

## Pontos de destaque

- O Outbox desacopla a API do processamento pesado e das integrações com o X3.
- O `poller` usa lock e `skip_locked` para buscar eventos pendentes sem bloquear o banco inteiro.
- Os jobs têm retry, timeout e marcação de erro no banco.
- Eventos presos em `ENQUEUED` ou `PROCESSING` são recuperados pelo poller.
- O matching de pedido combina regras determinísticas com similaridade textual.
- O primeiro uso de embeddings pode precisar baixar o modelo `all-MiniLM-L6-v2` para `./models`; garanta cache ou acesso à rede no ambiente onde o worker roda.
- Logs são enviados para console e também para `logs.log`.
- Alguns jobs gravam XMLs de request/response em arquivos locais, como `request_order.xml`, `response_order.xml`, `request_billing.xml` e `response_billing.xml`, para facilitar depuração.

## Observações operacionais

- Não use `container_name` em serviços que precisam ser escalados pelo Compose.
- O `rq-worker` já está sem `container_name`, então aceita `--scale`.
- Se aumentar a quantidade de workers, monitore o X3, o Postgres e o Redis para evitar excesso de chamadas simultâneas.
- O upload aceita apenas XMLs e a regra atual processa NF-e modelo 55.
- XML duplicado é bloqueado pela chave da NF-e.


## Fluxo dos Jobs

```text
Upload XML -> Enqueue -> Poller -> Worker
```
