# Chatbot RAG para atendimento aos discentes de pós-graduação da UEM

Código do protótipo desenvolvido no Trabalho de Conclusão de Curso
**"Projeto e desenvolvimento de um chatbot para atendimento aos discentes de
pós-graduação da UEM"**, do curso de Engenharia de Software da Universidade
Estadual de Maringá (UEM), 2026.

- Autor: Raphael Ichiro Inoue
- Orientadora: Prof.ª Dr.ª Thelma Elita Colanzi

O assistente responde a dúvidas sobre normas e procedimentos da pós-graduação
com base apenas em documentos oficiais publicados pela secretaria, cita a
fonte de cada resposta (título, versão, página e link oficial) e encaminha a
conversa a um atendente humano quando os documentos não respondem, quando a
pergunta exige análise individual ou quando o contato pede. O estudo da
monografia usou o escopo do Centro de Tecnologia (CTC) e do Programa de
Pós-Graduação em Ciência da Computação (PCC).

## Como funciona

- **Curadoria documental:** a secretaria envia o PDF oficial pelo Django Admin,
  confere o texto extraído e publica; cada publicação gera um índice versionado,
  ativado de forma atômica, sem interromper o atendimento.
- **Recuperação híbrida:** busca vetorial (pgvector) e textual (Full Text
  Search do PostgreSQL), fundidas por *Reciprocal Rank Fusion*, sobre fragmentos
  pai-filho e com filtros de universidade, centro, programa e vigência.
- **Orquestração:** composição fixa de etapas em LangChain LCEL: triagem do
  público, roteamento da intenção, análise da consulta, recuperação, avaliação
  da suficiência das evidências com uma reformulação, resposta estruturada e
  verificação das citações contra os trechos recuperados.
- **Atendimento:** integração com o Chatwoot por webhook e AgentBot; a etiqueta
  `human_handoff` passa a conversa ao atendente e a devolve ao assistente.
- **Avaliação:** conjunto de perguntas de referência com decisão e documentos
  esperados, e métricas de recuperação, decisão e citação calculadas pelo painel.

## Tecnologias

- Django e Django Admin para operação e curadoria;
- Django Ninja para healthchecks, OpenAPI e webhook do Chatwoot;
- PostgreSQL com pgvector e Full Text Search para recuperação híbrida;
- Celery com Redis para extração, indexação e entregas assíncronas;
- LangChain LCEL para documentos, particionamento, embeddings, recuperação e
  etapas tipadas do modelo de linguagem;
- OpenRouter para o modelo de chat e de embeddings;
- Chatwoot como canal de atendimento e Caddy como gateway local;
- Docker e Docker Compose para executar todos os serviços.

## Estrutura

| Caminho | Conteúdo |
|---|---|
| `src/rag_tcc_django/` | aplicação Django: `documents` (corpus), `rag` (índices, recuperação e orquestração), `channels` (Chatwoot e conversas), `evaluation` (avaliação) |
| `templates/` | telas do painel administrativo |
| `tests/` | testes automatizados (pytest), executados contra PostgreSQL com pgvector |
| `docker/` | configuração do gateway (Caddy) e da integração com o Chatwoot |
| `scripts/local-stack` | sobe a aplicação, o Chatwoot e o gateway juntos e sincroniza a integração |
| `scripts/test` | executa os testes com um PostgreSQL efêmero |
| `evaluation/` | esquema e conjuntos de perguntas de referência usados no estudo |

O `Dockerfile`, o `compose.yaml` e o `requirements.lock` da raiz são os
artefatos canônicos de execução.

## Início rápido

Prepare os arquivos locais, sem versionar credenciais:

```bash
cp .env.django.example .env.django
mkdir -p .secrets
openssl rand -hex 32 > .secrets/django_postgres_password.txt
openssl rand -hex 50 > .secrets/django_secret_key.txt
```

Configure em `.env.django` o provedor de chat, o provedor de embeddings e a
chave do OpenRouter. Depois construa e inicie a aplicação:

```bash
docker build -t rag-tcc-django:local .
docker compose --env-file .env.django config
docker compose --env-file .env.django up --detach --wait
```

Crie o primeiro usuário administrativo:

```bash
docker compose --env-file .env.django exec django-api \
  rag-tcc-django-manage createsuperuser
```

Interfaces locais:

- Admin: <http://127.0.0.1:8001/admin/>
- documentação Django Ninja: <http://127.0.0.1:8001/api/docs>
- readiness: <http://127.0.0.1:8001/health/ready>

Para o ambiente completo, com o Chatwoot e o gateway, use
`scripts/local-stack up`.

## Publicar documentos

1. Abra o Admin; Curadores entram no **Corpus do assistente**.
2. Use **Adicionar documento**, envie o PDF oficial com camada de texto e
   informe a URL oficial e a aplicabilidade UEM/centro/programa; para atualizar uma fonte,
   use **Enviar nova versão** no cartão correto.
3. Aguarde o processamento e confira a prévia do conteúdo.
4. Use **Aprovar e publicar** e revise as versões incluídas e excluídas.
5. Aguarde o selo **Publicado no assistente**.
6. Cadastre uma pergunta em **Conjunto de referência**, use **Avaliar somente
   as perguntas selecionadas** e confira resposta e fontes na execução gerada.

Uma publicação bem-sucedida produz um índice com `vector_count > 0`,
`lexical_count == vector_count`, estado `Ativo` e `is_active=true`.

## Desenvolvimento e testes

```bash
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check src tests
scripts/test
```

Os testes usam exclusivamente PostgreSQL/pgvector. O comando inicia uma
instância dedicada e efêmera na porta local `55432`, sem usar o banco da
aplicação.

## Uso com pessoas reais

O piloto com usuários reais permanece desabilitado até a aprovação
institucional.
As respostas do assistente não constituem decisão da secretaria nem da
coordenação.

## Licença

Distribuído sob a licença MIT; veja o arquivo [LICENSE](LICENSE).
