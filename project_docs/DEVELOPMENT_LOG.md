# DEVELOPMENT_LOG

## Etapa 1 - Fundacao do Mestre RPG AI

- **Data:** 2026-11-20
- **Status:** CONCLUIDA
- **Objetivos:** criar a base web, configuracoes, diagnostico Ollama, frontend inicial, scripts, documentacao e testes.

### Implementacao

- Estrutura modular criada em `app/`, `tests/`, `scripts/`, `data/` e `project_docs/`.
- FastAPI configurada com lifespan, pagina inicial, saude geral e saude do Ollama.
- Cliente Ollama implementado com verificacao de `/api/version`, `/api/tags` e instalacao do modelo.
- Ambiente Python 3.12.10 instalado e ambiente virtual criado em `.venv`.

### Dependencias adicionadas

- FastAPI, Uvicorn, HTTPX, Pydantic Settings, Jinja2, Pytest e pytest-asyncio.

### Validacao

- Ambiente instalado e validado com Python 3.12.10.
- Dependencias instaladas no ambiente virtual `.venv`.
- Resultado de `pytest -v`: 7 testes aprovados, 0 falhas.
- Servidor iniciado efetivamente com `python run.py` em `127.0.0.1:8000`.
- Navegador validou `http://127.0.0.1:8000/` com titulo "Mestre RPG AI" e estados visuais.
- `GET /` respondeu HTTP 200.
- `GET /api/health` respondeu `"status": "ok"`.
- `GET /api/health/ollama` respondeu no ambiente real com Ollama disponivel e modelo `gemma3:12b` instalado.
- Os testes com mocks comprovaram Ollama indisponivel e modelo ausente sem impedir o servidor.
- `data/logs/app.log` foi criado e registrou inicializacao, encerramento e falha simulada de Ollama.

### Erros encontrados e solucoes

- O sistema nao possuia Python 3.12 inicialmente; Python 3.12.10 foi instalado e o `.venv` foi recriado com essa versao.
- Nenhum erro de implementacao impediu a aprovacao dos testes.

### Decisoes tecnicas

- Pydantic Settings usa variaveis de ambiente com nomes diretos, como `HOST`, `PORT` e `OLLAMA_MODEL`.
- O arquivo YAML permanece como exemplo nesta etapa; nao foi introduzida carga YAML adicional.
- O Ollama nao participa do lifespan, garantindo inicializacao independente.

### Pendencias

- Nenhuma pendencia da Etapa 1.
- Etapa 2 nao iniciada.

## Microetapa 2.1 - Infraestrutura do banco de dados

- **Data:** 2026-11-20
- **Status:** CONCLUIDA
- **Objetivos:** criar infraestrutura inicial SQLite, SQLAlchemy e Alembic sem modelos ou endpoints de dados.

### Implementacao

- Criado `app/core/database.py` com engine SQLAlchemy, sessao, contexto de fechamento e consulta de disponibilidade.
- Criada `app/core/database_models.py` com uma base Declarative vazia.
- Criado `alembic.ini` e o pacote `migrations/`, sem revisoes ou tabelas.
- Adicionado caminho configuravel para `data/mestre_rpg.db`, com criacao automatica do diretorio.
- `/api/health` passou a informar o estado do banco como `ok` ou `degraded`, sem impedir o servidor.
- Nenhuma tabela de usuario, campanha, autenticacao ou permissao foi criada.
- O comportamento de Ollama permaneceu separado e sem alteracoes.

### Dependencias adicionadas

- SQLAlchemy >=2.0,<3.0
- Alembic >=1.14,<2.0

### Validacao

- Resultado de `pytest -v`: 10 testes aprovados, 0 falhas.
- Testes de banco em memoria, banco temporario em disco e gerenciamento de sessao aprovados.
- `alembic current` confirmou o contexto SQLite.
- `alembic history` confirmou a configuracao sem revisoes criadas.
- Servidor iniciado com `python run.py` em `127.0.0.1:8000`.
- `GET /` respondeu HTTP 200.
- `GET /api/health` respondeu status geral `ok` e banco `ok`.
- `GET /api/health/ollama` permaneceu funcional.
- Arquivo SQLite criado em `data/mestre_rpg.db`.

### Erros encontrados e solucoes

- A primeira versao do teste esperava que `Session.is_active` fosse falso apos fechamento; o comportamento observado mostrou que essa propriedade nao representa o fechamento. O teste foi corrigido para usar `session_scope()` e verificar encerramento da transacao.

### Decisoes tecnicas

- SQLAlchemy usa URL SQLite configuravel e URL relativa ao projeto por padrao.
- Em banco temporario, strings `sqlite:///:memory:` usam pool adequado.
- Alembic reutiliza a configuracao central da aplicacao.
- Nenhuma migracao foi criada ou aplicada porque esta microetapa nao possui tabelas.

### Pendencias

- Nenhuma pendencia da Microetapa 2.1.
- Microetapa 2.2 nao iniciada.

## Auditoria tecnica da Microetapa 2.1

- **Data:** 2026-11-20
- **Status:** CONCLUIDA
- **Resultado:** APROVADA PARA MERGE, sujeita a existencia segura da branch destino.

### Problemas encontrados e classificacao

- **Media:** `session_scope()` fechava a sessao mas nao implementava rollback ou separacao explicita entre leitura e escrita.
- **Media:** falta de transacao transacional com commit explicito e rollback.
- **Media:** ausencia de PRAGMA foreign keys e busy_timeout por conexao.
- **Baixa:** falta de estrategia WAL para banco SQLite em disco.
- **Media:** `/api/health` executava SQLAlchemy em handler assincrono.
- **Alta para operacoes futuras:** Alembic ignorava uma URL temporaria fornecida pela configuracao de migracao.
- **Media:** cobertura insuficiente para falhas de conexao, excecoes, isolamento e descarte do engine.
- **Baixa:** configuracao do Alembic emitia aviso de path separator.

### Correcoes realizadas

- `session_scope()` passou a operar sem commit automatico, com rollback e encerramento garantido.
- Adicionado `transaction_scope()` com commit em sucesso e rollback em excecao.
- SQLAlchemy passou a ativar foreign keys, busy timeout e, em disco, WAL.
- Banco em memoria continua com StaticPool e nao ativa WAL.
- `/api/health` passou a ser sincronizado e reporta banco degradado sem expor detalhes internos.
- Alembic passou a respeitar uma URL fornecida em `Config`; usa a URL central apenas como fallback.
- Adicionado `path_separator = os` ao `alembic.ini`.
- Ampliados testes de memoria, disco, diretorios, sessoes, rollback, commit, isolamento, indisponibilidade, pragmas e Alembic.

### Validacao

- Suíte ampliada: 21 testes aprovados, 0 reprovados.
- Python 3.12.10 no Windows validado.
- `alembic current` executado sem alterar dados.
- Servidor iniciado com `python run.py`.
- `GET /` respondeu HTTP 200.
- `GET /api/health` respondeu status geral `ok` e banco `ok`.
- `GET /api/health` com banco indisponivel foi testado como `degraded`.
- `/api/health/ollama` manteve o estado separado e funcional.
- Inspecao SQLite confirmou que nenhuma tabela de negocio foi criada.

### Decisoes tecnicas

- Read-only e escritas possuem ciclos separados para evitar commits implicitos.
- PRAGMA foreign_keys e busy_timeout sao aplicados em toda conexao SQLite.
- WAL e aplicado apenas em banco em disco.
- Falhas de banco sao ocultadas no endpoint e representadas por estado degradado.
- Nenhuma migracao funcional foi criada.

### Operacoes Git

- Auditoria realizada na branch `microetapa-2.1`.
- Nenhum comando destrutivo ou force push utilizado.
- A branch destino correta foi confirmada como `v0.1`; nao existe branch `V.01`.
- Commit de origem da Microetapa 2.1: `1eba1fc`.
- Commit final da auditoria antes do merge: `fda2d07`.
- Integracao validada em `v0.1` pelo commit de merge `b8a0fe2`.

## Microetapa 2.2 - Cadastro e gerenciamento interno de usuarios

- **Data:** 2026-11-20
- **Branch:** `microetapa-2.2`
- **Status:** PRONTO PARA AUDITORIA
- **Objetivos:** implementar modelo, schemas, repository, service, migracao e testes de usuarios sem HTTP ou autenticacao.

### Implementacao

- Criado `app/core/user_engine/` com schemas, repository e service.
- Adicionado modelo SQLAlchemy `User` reutilizando `Base`.
- Campos incluem UUID, username, email, display_name, is_active, created_at e updated_at.
- Username e email sao normalizados em minusculas.
- Criada validacao para tamanhos e caracteres permitidos.
- Criada migracao Alembic `7dce4f9a21b1` para a tabela users.
- Service oferece criar, buscar, listar, atualizar, desativar e reativar usuarios.

### Dependencias

- Nenhuma dependencia nova; Pydantic existente faz a validacao basica de e-mail.

### Validacao

- Suíte completa inicial: 46 testes aprovados, 0 reprovados.
- Cobertos: validacoes, normalizacao, duplicidade, buscas, paginacao, atualizacao, estados, persistencia, rollback e migracao.
- Testes da Etapa 1 e das Microetapas 2.1 e 2.2 integrados na mesma suite.
- Servidor iniciado em `127.0.0.1:8000`; `/`, `/api/health` e `/api/health/ollama` responderam corretamente.
- Nenhuma dependencia externa nova foi necessaria.

### Pendencias

- Revisao final de imports e diff.
- Inicializacao real do servidor e rotas existentes.
- Publicacao da branch microetapa-2.2.
- Microetapa 2.3 nao iniciada.

## Microetapa 2.3 - Autenticacao e sessoes

- **Data:** 2026-11-20
- **Status:** PRONTO PARA AUDITORIA
- **Branch:** microetapa-2.3
- **Baseline:** v0.1 em 9535c1443ea438981829f07f769be6b9ecdd04fc ou descendente autorizado.

### Implementacao

- Senhas Argon2id via pwdlib.
- Modelo User recebeu password_hash nullable.
- Criada entidade UserSession com token_hash e csrf_token_hash.
- Implementados auth repository, service, schemas e dependencias.
- Implementados POST /api/auth/login, GET /api/auth/me e POST /api/auth/logout.
- Cookie mestre_session usa atributos HttpOnly, SameSite=Lax e Secure fora do ambiente local.
- CSRF exige X-CSRF-Token e valida origin para operacoes de estado.

### Limites conhecidos

- Rate limiting persistente nao foi implementado nesta etapa.
- Conta provisionamento publico nao foi implementado.
- Exposicao publica antes da 2.4 exige implementar limitacao persistente de tentativas.

### Dependencias

- pwdlib[argon2] >=0.2,<1.0

### Validacao final

- Suíte completa: 76 testes aprovados, 0 reprovados.
- Upgrade head, downgrade para 8e1a4b2c53d7 e reupgrade head aprovados em banco temporario.
- Servidor iniciado em 127.0.0.1:8000.
- `/`, `/api/health` e `/api/health/ollama` responderam corretamente.
- Rate limiting persistente ficou registrado como limitacao para exposicao publica.

### Correcoes da auditoria preliminar

- `test_migration_auth_upgrade_downgrade_reupgrade` agora executa upgrade head, downgrade para 8e1a4b2c53d7 e reupgrade head, validando tabelas e colunas.
- `validate_origin()` rejeita ausencia simultanea de Origin e Referer e valida origens confiaveis configuradas.
- Desenvolvimento local aceita origens locais padrao; producao exige `TRUSTED_ORIGINS`.
- Login de conta inexistente ou sem senha executa verificacao Argon2 ficticia para reduzir diferencas temporais.

### Correcao pos-auditoria de desempenho

- O PasswordHash recomendado e o hash Argon2 ficticio sao reutilizados por processo com cache lru_cache.
- Novas instancias de AuthService nao recalculam o hash ficticio.
- Contas inexistentes, inativas ou sem senha continuam executando uma verificacao ficticia.

## Correcoes apos auditoria da Microetapa 2.2

- **Data:** 2026-11-20
- **Commit auditado:** `717794830db74295358e9a03c9b95a99f10d4846`
- **Status:** PRONTO PARA NOVA AUDITORIA

### Correcoes implementadas

- Substituidos os indices convencionais por indices unicos funcionais em `LOWER(username)` e `LOWER(email)`.
- Atualizado o modelo SQLAlchemy para refletir as expressões funcionais.
- Atualizada a revisao inicial da tabela users.
- Criada revisao Alembic corretiva `8e1a4b2c53d7` para bancos ja migrados.
- O downgrade corretivo restaura indices convencionais antes da retirada da tabela pela revisao base.
- A fixture de usuarios passou a executar `alembic upgrade head` em banco SQLite temporario.
- Mantido o teste separado de upgrade/downgrade.
- Adicionados testes diretos de insercao com `Jogador`/`jogador` e `Mestre@exemplo.com`/`mestre@exemplo.com`.
- Documentada a limitacao da validacao basica de e-mail; nao foi adicionada dependencia nova.

### Validacao

- Suíte completa: 49 testes aprovados, 0 reprovados.
- Testes do UserService executados sobre estrutura criada pela migracao real.
- Insercoes diretas no SQLite rejeitadas para duplicidade case-insensitive.
- Migração upgrade head e downgrade base validadas em banco temporario.

## Correcao final do historico Alembic da Microetapa 2.2

- **Data:** 2026-11-20
- **Status:** PRONTO PARA NOVA AUDITORIA
- A revisao original `7dce4f9a21b1` foi restaurada com indices convencionais.
- A revisao `8e1a4b2c53d7` permanece como conversao para indices funcionais LOWER.
- Bancos novos chegam diretamente ao estado head com unicidade case-insensitive.
- Bancos ja existentes aplicam a revisao corretiva sem alterar dados.
- Dados conflitantes fazem a conversao falhar antes da substituicao dos indices e sem apagar registros.
- Testes cobrem upgrade intermediario, preservacao de dados, indices funcionais, downgrade/reupgrade e falha segura.

## Microetapa 2.4 - Convites individuais

- **Data:** 2026-11-20
- **Branch:** microetapa-2.4
- **Status:** PRONTO PARA AUDITORIA
- **Baseline:** v0.1 em f1c6084ac1d03ee85980aa6d1c44a7add9b8e228

### Implementacao

- Criado modelo `UserInvite` com token hash, validade, estados, criador e usuario utilizado.
- Criado campo opcional `campaign_id` sem chave estrangeira ou tabela de campanha.
- Criado motor interno de convites com criação, consulta, revogação e aceite.
- Aceite cria usuário, define senha Argon2id e consume o convite na mesma transação.
- Adicionado endpoint publico protegido por origem `POST /api/invites/accept`.
- Criacao e consulta administrativa permanecem fora de endpoints nesta etapa.

### Configuracao

- Validade padrao de convites: 48 horas por `INVITE_VALIDITY_HOURS`.

### Migracao

- Criada revisao 4a7c2e1d9f60, descendente de 9c41d7e2a8f5.
- Migração cria tabela, índices e chaves estrangeiras de convite.

### Pendencias

- Auditoria técnica da Microetapa 2.4.
- Microetapa 2.5 nao iniciada.

## Correcoes da auditoria da Microetapa 2.4

- **Data:** 2026-11-20
- **Branch:** microetapa-2.4
- **Status:** PRONTO PARA NOVA AUDITORIA
- O convite passou a reutilizar UserService.create_in_session e AuthService.set_password_in_session na mesma transacao.
- AuthService.create_session continua sendo chamado somente apos o commit do cadastro e consumo.
- Foi incluido lock local por instancia para serializar aceitações concorrentes do mesmo processo.
- A atualização condicional do convite continua protegendo consumo simultâneo por atualização SQL.
- O teste de concorrência agora exige exatamente uma operação bem-sucedida e uma rejeição InviteUsedError.
- Confirmado que o estado final possui exatamente um usuário novo, um convite utilizado e uma sessão para o vencedor.
- Teste de integraçao valida chamadas a create_in_session, set_password_in_session e create_session.
- Teste de concorrencia exige a segunda operação falhar especificamente com InviteUsedError.
- Operacoes administrativas nao possuem caminhos HTTP.
- Suíte completa corrigida: 91 testes aprovados, 0 reprovados.
- Suíte final da correção: 93 testes aprovados, 0 reprovados.
- Removido lock exclusivo por instancia em aceite de convites.
- Concorrência testada com duas instancias independentes sobre a mesma base SQLite.
- Erros inesperados de criacao ou senha agora propagam sem conversao em erro de dominio.
- O booleano administrativo continua como confirmação interna e nao representa autorização segura por papel.
- Endpoints administrativos continuam inexistentes.
- Rate limiting persistente permanece pendente antes da exposição pública externa.

## Microetapa 2.5.1 - Estrutura fundamental de campanhas

- **Data:** 2026-11-20
- **Branch:** `microetapa-2.5.1`
- **Baseline:** `origin/v0.1` em `b21962ea92b71ac81e85fffef7224ced7d182ba0`, incluindo a integracao da Microetapa 2.4.
- **Status:** PRONTO PARA AUDITORIA; nao representa aprovacao formal.

### Implementacao

- Criados os modelos SQLAlchemy `Campaign` e `CampaignAuditEvent`, com UUIDs, timestamps, Owner referenciado por FK, estados, classificacao, frequencia e datas.
- Criados repository, service, schemas e rotas autenticadas para criar/listar/consultar/editar campanhas, controlar transicoes e consultar a auditoria do Owner.
- O Owner e sempre derivado da identidade autenticada. Escritas exigem origem confiavel e CSRF.
- Rotas: `GET/POST /api/campaigns`, `GET/PATCH /api/campaigns/{id}`, `POST /api/campaigns/{id}/{start,pause,resume,end,reopen}` e `GET /api/campaigns/{id}/audit`.
- O estado inicial e `PREPARATION`; o Owner pode iniciar, pausar, retomar, encerrar e explicitamente reabrir uma campanha encerrada para `PREPARATION`.
- Campanhas encerradas permanecem consultaveis e preservadas; nao existe rota de exclusao.
- A classificacao de duracao pode ser alterada enquanto a campanha nao estiver encerrada. A sessao planejada aceita 120 a 240 minutos e tem padrao de 180 minutos.
- Eventos de criacao, atualizacao, classificacao e transicao sao gravados atomicamente com a alteracao. Operacoes nao autorizadas sao rejeitadas e registradas pelo logger existente.
- O limite global opcional e configuravel pela variavel `CAMPAIGN_MAX_TOTAL`; o padrao e sem limite. Como nao existe infraestrutura ADM, nao foi adicionado painel nem permissao administrativa.
- A duracao real nao e calculada sem dados de sessoes. `UserInvite.campaign_id` permanece nullable e sem FK nesta etapa.

### Migracao

- Nova revisao `5f3a9d8c1b42`, descendente de `4a7c2e1d9f60`.
- Upgrade, downgrade para a revisao anterior e reupgrade foram exercitados em banco temporario.
- A validacao preserva a tabela e o convite preexistente com `campaign_id=NULL`; a migracao nao altera revisoes historicas.

### Validacao

- Testes focalizados de campanhas: 21 aprovados.
- Suíte completa: 114 testes aprovados, 0 reprovados.
- Cobertura nova inclui criacao autenticada e Owner atribuido pelo backend, Owner inexistente/inativo, transicoes validas/invalidas, autorizacao, reabertura auditada, preservacao de encerradas, classificacao, datas/duracao, FKs, limite opcional, CSRF, rollback em falha de auditoria e compatibilidade de convites/migracao.
- A suíte exibiu um aviso de deprecacao do `starlette.testclient` sobre o uso de `httpx`; nao houve falha associada.
- As requisicoes de diagnostico do Pylance expiraram; a sintaxe e o comportamento foram validados pela execucao da suíte Python.

### Decisoes e limites

- Como nao havia servico de auditoria, foi adicionada uma tabela de eventos especifica de campanhas, nao um framework generico.
- A reabertura foi implementada explicitamente como `ENDED` -> `PREPARATION`, conforme a regra de reabertura pelo Owner, e gera evento `reopened`.
- O limite global configuravel e opcional e nao introduz quota por usuario. A configuracao administrativa em interface segue fora do escopo.
- Participantes, sessoes, personagens, permissao administrativa, IA narrativa, exclusao fisica e rate limiting persistente nao foram implementados.

## Microetapa 2.5.2 - Participantes e convites de campanha

- **Data:** 2026-11-22
- **Branch:** `microetapa-2.5.2`
- **Status:** IMPLEMENTACAO CONCLUIDA; AGUARDA NOVA AUDITORIA

### Implementacao

- Adicionado `CampaignParticipant`, com vinculo unico por campanha/usuario, estado ativo e timestamps de ingresso/saida. O modelo nao atribui papeis permanentes de Owner ou GM.
- Adicionadas rotas para Owner criar/listar/revogar convites, listar/remover Players e para Player sair voluntariamente. Players ativos tambem podem consultar apenas as campanhas de que participam e os dados basicos dessas campanhas.
- O aceite de convite por conta nova cria a participacao; um aceite autenticado permite a usuarios existentes entrar em outra campanha. Ambos vinculam o Player e consomem o convite na mesma transacao.
- O limite de quatro Players e revalidado atomicamente com `BEGIN IMMEDIATE` no SQLite e bloqueio da linha da campanha nos demais dialetos.
- Somente `PREPARATION` e `ACTIVE` aceitam novos Players. A criacao de convite nao e bloqueada por estado.
- A auditoria registra criacao, aceite, revogacao, remocao e saida voluntaria. Convites listados incluem apenas estado e metadados; o token e retornado somente na criacao.
- A nova migracao `7c2d1f6a930b` cria a tabela de participantes e adiciona FK/index para `user_invites.campaign_id`, mantendo nullable para convites legados.
- GM por sessao e transferencia de Owner foram explicitamente adiados; nao ha endpoints ou privilegios de GM nesta etapa.

### Validacao

- Testes focalizados de participantes, campanhas e convites: 50 aprovados, 0 reprovados.
- A suite exibiu avisos existentes de deprecacao do `starlette.testclient`/`httpx` e de reflexao de indices de expressao SQLite; nao houve falha associada.
- Diagnosticos do editor: nenhum erro nos arquivos Python alterados.

## Microetapa 2.5.3 - Fundacao central de autorizacao

- **Data:** 2026-11-22
- **Branch:** `microetapa-2.5.3`
- **Status:** IMPLEMENTACAO CONCLUIDA; AGUARDA NOVA AUDITORIA

### Implementacao

- Criado `authorization_engine` com contexto imutavel de autorizacao, resolucao de identidade/papeis no banco e dependencias FastAPI para Owner/Player ou ADM.
- `User.is_admin` e persistido e false por padrao; nenhuma rota de concessao administrativa foi criada.
- Owner vem de `Campaign.owner_user_id`; Player exige `CampaignParticipant.is_active`; ADM e avaliado independentemente e nao concede acesso a campanha implicitamente.
- Os guards dependem da identidade carregada pela sessao autenticada, ignoram papeis/IDs enviados pelo cliente e rejeitam configuracao sem papeis permitidos.
- Nenhuma rota existente foi migrada; GM, WebSocket e ferramentas de IA permanecem fora do escopo.
- Nova migracao `a4c921f07b31` adiciona a flag ADM sem promover contas existentes.

### Validacao

- Testes focalizados de autorizacao, autenticacao, usuarios e participantes: 71 aprovados, 0 reprovados.
- O teste de migracao confirma que contas existentes recebem `is_admin=false` e que o downgrade remove a coluna.
- Avisos de deprecacao do `starlette.testclient`/`httpx` e de reflexao de indices SQLite ocorreram sem falhas associadas.

## Microetapa 2.6.1 - Persistencia de sessoes de campanha

- **Data:** 2026-11-26
- **Status:** IMPLEMENTACAO CONCLUIDA

### Implementacao

- Criada a entidade `CampaignSession`, persistida em `campaign_sessions`, com UUID, `campaign_id` obrigatorio e timestamps de criacao/atualizacao.
- A FK para campanhas usa `ON DELETE RESTRICT`; um indice atende consultas por campanha. A cardinalidade muitos-para-um segue o padrao atual de FK, sem adicionar navegacao ORM.
- A migracao reversivel `cc26e10a71bd` cria a tabela e o indice; o downgrade remove ambos.
- Nenhuma rota, servico, estado de sessao, permissao ou funcionalidade de jogo foi adicionada.

### Validacao

- Testes direcionados de sessoes e campanhas: 26 aprovados, 0 reprovados.
- O teste de migracao validou upgrade, downgrade e novo upgrade; os testes confirmaram persistencia de varias sessoes por campanha e integridade referencial `RESTRICT`.
- Avisos existentes de deprecacao do `starlette.testclient`/`httpx` e de reflexao de indices de expressao SQLite ocorreram sem falhas associadas.

## Microetapa 2.6.2 - Ciclo de vida das sessoes

- **Data:** 2026-11-26
- **Status:** IMPLEMENTACAO CONCLUIDA

### Implementacao

- `CampaignSession` agora persiste `SCHEDULED`, `ACTIVE`, `PAUSED`, `COMPLETED` ou `CANCELLED`; a migracao `f48e2d903a6c` define `SCHEDULED` para registros existentes e tem downgrade reversivel.
- O servico valida a matriz de transicoes e bloqueia os estados terminais; no SQLite usa transacao imediata e, nos demais bancos, bloqueio da linha.
- `started_at` registra somente a primeira ativacao; `paused_at` acompanha a pausa mais recente; `completed_at` e `cancelled_at` registram a entrada no estado terminal; `updated_at` muda em toda transicao.
- Rotas autenticadas permitem Owner criar e administrar, e Owner/Player ativo consultar. A identidade e os papeis sao resolvidos pela autorizacao central; ADM nao tem bypass.
- Nao foram criados historico completo de eventos, GM, participantes de sessao, personagens ou combate.

### Validacao

- Testes direcionados de ciclo de vida, persistencia, participantes e autorizacao: 24 aprovados, 0 reprovados.
- Cobertos todos os pares de transicao, timestamps, estados terminais, autorizacao por papel, isolamento entre campanhas e upgrade/downgrade com preservacao de dados.
- Avisos existentes de deprecacao do `starlette.testclient`/`httpx` e de reflexao de indices de expressao SQLite ocorreram sem falhas associadas.

## Microetapa 2.6.3 - Designacao de GM por sessao

- **Data:** 2026-11-26
- **Status:** IMPLEMENTACAO CONCLUIDA

### Implementacao

- `CampaignSession.gm_user_id` e opcional, limitado a um GM por sessao e protegido por FK para `users`; a migracao reversivel `e236ac904b7d` preserva sessoes existentes sem GM.
- Somente o Owner pode designar, substituir ou remover o GM. A camada central permite consulta apenas a Owner/Player ativo; o candidato e validado no banco como Owner ativo ou Player ativo da campanha.
- Quando um Player designado sai ou e removido, todas as suas designacoes naquela campanha sao limpas na mesma transacao. A designacao do Owner nao e afetada.
- GM nao e papel global, nao cria vinculo de Player e nao ganha permissoes operacionais adicionais.

### Validacao

- Testes direcionados de GM, sessoes, participantes e autorizacao: 27 aprovados, 0 reprovados.
- Cobertos designacao, substituicao, consulta, remocao, elegibilidade, isolamento, saida/remocao de Player e migracao reversivel.
- Avisos existentes de deprecacao do `starlette.testclient`/`httpx` e de reflexao de indices de expressao SQLite ocorreram sem falhas associadas.

## Microetapa 2.6.4 - Acesso dos Players as sessoes

- **Data:** 2026-11-26
- **Status:** VERIFICACAO CONCLUIDA

### Verificacao

- A implementacao existente ja autoriza Owner e Player ativo pelas dependencias centrais; listagem e consulta filtram a sessao pela campanha da rota.
- Saida e remocao desativam o vinculo de Player, revogando imediatamente as consultas sem associacao individual de participantes por sessao.
- Nenhuma alteracao de producao foi necessaria. Foram acrescentados testes direcionados para acesso antes/depois de remocao e saida.

### Validacao

- Testes direcionados de acesso a sessoes: 6 aprovados; limite de quatro Players, incluindo concorrencia: 2 aprovados; total 8 aprovados, 0 reprovados.
- Os avisos existentes de deprecacao do `starlette.testclient`/`httpx` e reflexao de indices SQLite ocorreram sem falhas associadas.

## Microetapa 2.6.6 - Desativacao consistente de usuarios

- **Data:** 2026-11-26
- **Status:** IMPLEMENTACAO CONCLUIDA

### Implementacao

- Desativar uma conta encerra atomicamente todos os vinculos ativos de Player, registra `ended_at` e remove todas as designacoes de GM do usuario, atualizando `CampaignSession.updated_at`.
- Campanhas, sessoes, historico, propriedade e designacoes de outros usuarios sao preservados. A desativacao tambem revoga as sessoes de autenticacao existentes.
- SQLite inicia a transacao de desativacao com `BEGIN IMMEDIATE` para serializar a operacao.

### Validacao

- Testes direcionados de desativacao, reativacao, limpeza de GM e limite de Players: 9 aprovados, 0 reprovados.
- `git diff --check` concluido sem erros.
- Avisos existentes de deprecacao do `starlette.testclient`/`httpx` e reflexao de indices SQLite ocorreram sem falhas associadas.

## Microetapa 2.7.2 - Modelo persistente de espectadores

- **Data:** 2026-11-26
- **Status:** IMPLEMENTACAO CONCLUIDA

### Implementacao

- Criada a entidade `CampaignSpectator`, independente de `CampaignParticipant`, com estado ativo e timestamps de ingresso/encerramento.
- A unicidade campanha/usuario preserva o registro revogado e permite reativacao no mesmo registro. FK de campanha usa `CASCADE`; FK de usuario usa `RESTRICT`.
- Foram adicionados indices para consulta por campanha/estado e por usuario. Nenhum convite, servico, rota ou regra de autorizacao foi alterado.

### Validacao

- Testes direcionados de persistencia, unicidade, revogacao, reativacao, FKs e migração: 7 aprovados, 0 reprovados.
- Upgrade, downgrade e novo upgrade da migracao foram verificados; `git diff --check` nao encontrou erros.
- Avisos existentes de reflexao de indices de expressao SQLite ocorreram sem falhas associadas.

## Microetapa 2.7.3 - Convites e vinculos de espectadores

- **Data:** 2026-11-26
- **Status:** IMPLEMENTACAO CONCLUIDA

### Implementacao

- `UserInvite` aceita os propositos `player` e `spectator`; convites de espectador guardam o ID de uma conta existente e ativa, localizada por e-mail normalizado.
- Convites de espectador mantem token hash de uso unico, validade padrao de 48 horas, revogacao e bloqueio transacional de pendencias duplicadas ou vinculos ativos.
- A aceitacao exige usuario ativo e destinatario correspondente; bloqueia Owner/Player ativo da campanha, permite Player de outra campanha e cria/reativa somente `CampaignSpectator`, sem usar `_add_player`.
- Consumo do token e criacao/reativacao do vinculo ocorrem na mesma transacao. O Owner pode revogar o vinculo ativo, preservando a linha e registrando `ended_at`.
- A nova migracao reversivel `7b36a4e19c20` adiciona o destinatario e a constraint de proposito sem alterar migracoes anteriores; o downgrade recusa prosseguir se existirem convites ou vinculos de espectador, evitando perda de dados.
- Nenhuma rota ou guarda de autorizacao foi alterada.

### Validacao

- Testes direcionados de espectadores, migracao e regressao de convites/participantes Player: 53 aprovados, 0 reprovados.
- `git diff --check` concluido sem erros.
- Avisos existentes de reflexao de indices SQLite, adaptador datetime do Python 3.12 e deprecacao do `starlette.testclient` ocorreram sem falhas associadas.
- Na auditoria consolidada, a guarda do downgrade foi ampliada para bloquear tambem a perda de vinculos de espectador sem convite associado; o teste de regressao especifico passou.

## Microetapa 2.7.4.1 - Autorizacao de espectadores

- **Data:** 2026-11-26
- **Status:** IMPLEMENTACAO CONCLUIDA

### Implementacao

- `AuthorizationService.resolve()` adiciona `SPECTATOR` somente para conta ativa e vinculo ativo na campanha requisitada; Owners, Players e ADMs mantem seus papeis independentes, sem papel GM na resolucao.
- `require_campaign_read_access` e um guard dedicado a leituras; `require_campaign_roles` continua aceitando somente Owner/Player, sem conceder acesso implicito a ADM.
- Consultas de campanha e sessao, incluindo a lista de campanhas acessiveis, permitem vinculos ativos de espectador. Operacoes de escrita, auditoria, convites e administracao mantem seus guards atuais de autorizacao.
- Revogacao e desativacao bloqueiam novas autorizacoes. Nenhuma nova rota HTTP foi criada; foram modificados apenas os guards de autorizacao em rotas `GET` existentes (`GET /api/campaigns`, `GET /api/campaigns/{campaign_id}`, `GET /api/campaigns/{campaign_id}/participants`, `GET /api/campaigns/{campaign_id}/sessions`, `GET /api/campaigns/{campaign_id}/sessions/{session_id}` e `GET /api/campaigns/{campaign_id}/sessions/{session_id}/gm`) para permitir leitura por espectadores autorizados.

### Validacao

- Testes direcionados de autorizacao, campanhas, participantes, ciclo de vida e GM: 27 aprovados, 0 reprovados (executados em SQLite).
- Os testes cobrem isolamento, vinculo revogado, conta inativa, usuario externo, ADM sem vinculo, leituras autorizadas, escritas negadas e preservacao de Owner/Player/convites Player.

## Microetapa 2.7.5 - Integridade do ciclo de vida dos espectadores

- **Data:** 2026-11-28
- **Status:** APROVADA APOS AUDITORIA INDEPENDENTE

### Implementacao

- A desativacao de usuario (`UserService.deactivate`) encerra todos os vinculos ativos em `CampaignSpectator` (`is_active=False`, `ended_at`) na mesma transacao da desativacao da conta, preservando registros historicos; a reativacao (`UserService.reactivate`) nao restaura automaticamente os vinculos encerrados.
- A transicao de Spectator para Player (aceite de convite `player` na mesma campanha) encerra automaticamente o vinculo ativo de espectador na mesma transacao e antes da ativacao do participante (`session.flush()`), evitando estado intermediario persistido com ambos os vinculos ativos.
- Criacao e aceite de convites Spectator permitem campanhas em `PREPARATION`, `ACTIVE` e `PAUSED` e bloqueiam campanhas em `ENDED` nos servicos (`InviteService`), sem alterar as regras existentes de convites Player.
- A criacao de convite Spectator recusa destinatario que ja seja Owner ou Player ativo da mesma campanha, antes da persistencia de convite ou evento de auditoria; Player ativo de outra campanha segue elegivel.
- Rollback integral preserva a consistencia das operacoes em caso de falha.

### Validacao e auditoria

- Testes direcionados e relacionados executados em SQLite: **164 aprovados, 0 falhas, 292 warnings**; `git diff --check` sem erros.
- Auditoria independente concluiu pela aprovacao tecnica (`APROVADA`), registrando a limitacao de validacao exclusiva em SQLite (PostgreSQL e MySQL nao validados).

## Microetapa 2.7.6 - Cobertura HTTP de autorizacao e isolamento de espectadores

- **Data:** 2026-11-28
- **Status:** APROVADA TECNICA APOS AUDITORIA COM RESSALVAS

### Implementacao

- Ampliada exclusivamente a cobertura de testes HTTP em `tests/test_authorization.py` e `tests/test_campaign_participants.py`, sem alterar codigo de producao, rotas, modelos ou regras de autorizacao.
- Testes HTTP cobrem autorizacao de leitura (`require_campaign_read_access()` e rotas reais) para Owner, Player ativo e Spectator ativo; bloqueios de escrita, auditoria, convites, participantes, GM e ciclo de vida para Spectator; isolamento entre campanhas e sessoes; bloqueio para ADM sem vinculo autorizado (mantendo `require_adm`); desativacao e reativacao sem restauracao automatica de vinculo; e protecao dos endpoints de aceite Player contra tokens Spectator, preservando convites Player.

### Validacao e auditoria

- Testes executados em SQLite: **170 aprovados, 0 falhas, 304 warnings**; `git diff --check` sem erros.
- Auditoria independente: **APROVADA COM RESSALVAS**, seguida de aprovacao tecnica posterior, mantendo registradas como melhorias opcionais (nao bloqueantes e nao classificadas como defeitos confirmados):
  1. Testar falsificacao de parametros de identidade diretamente no endpoint sintetico de leitura (`/campaigns/{campaign_id}/read`).
  2. Verificar a persistencia do vinculo no proprio teste HTTP de aceite Player para novo usuario.

## Microetapa 2.7.7 - Consistencia dos eventos de auditoria de convites

- **Data:** 2026-11-28
- **Status:** APROVADA TECNICA APOS AUDITORIA COM RESSALVAS

### Implementacao

- O evento `invite_revoked` em `InviteService.revoke_campaign_invite()` passou a registrar `invite_id`, `purpose` e `recipient_user_id` com valores obtidos diretamente do convite revogado, sem inferencias (`recipient_user_id` serializado como string quando existente e `None` quando ausente).
- A revogacao e a criacao do evento de auditoria permanecem na mesma transacao, com rollback integral em falha; operacoes rejeitadas nao geram eventos de revogacao.
- `InviteService.revoke_invite()` administrativo permaneceu inalterado.

### Validacao e auditoria

- Testes direcionados e relacionados executados em SQLite: **96 aprovados, 0 falhas, 184 warnings**; `git diff --check` sem erros.
- Auditoria independente: **APROVADA COM RESSALVAS**, seguida de aprovacao tecnica posterior, mantendo registradas como melhorias opcionais (nao bloqueantes e nao classificadas como defeitos confirmados):
  1. Teste que injete falha especificamente durante a persistencia do evento de auditoria.
  2. Teste explicito de idempotencia ao repetir a revogacao de um convite ja revogado.

## Microetapa 2.7.8 - Atualizacao documental do bloco 2.7

- **Data:** 2026-11-28
- **Status:** IMPLEMENTACAO CONCLUIDA; AGUARDA REVISAO TECNICA

### Alteracoes e pendencias do bloco 2.7

- Corrigido o historico da Microetapa 2.7.4.1 (tratamento do achado #4 sobre alteracao dos guards em rotas `GET` existentes) e registradas as microetapas 2.7.5, 2.7.6 e 2.7.7 com seus resultados e ressalvas de auditoria.
- **Limitacoes preservadas:** todos os resultados de testes informados referem-se exclusivamente a SQLite; PostgreSQL e MySQL nao foram validados.
- **Pendencias:** o achado #8 (compatibilidade de timezone em comparacoes `DateTime(timezone=True)`) permanece pendente para a Microetapa 2.7.9; a auditoria consolidada final do bloco 2.7 permanece pendente.
- Melhorias opcionais das auditorias 2.7.5, 2.7.6 e 2.7.7 permanecem registradas apenas como sugestoes nao bloqueantes, sem constituir defeitos confirmados.

## Microetapa 2.7.9 - Consistencia temporal dos convites

- **Data:** 2026-12-01
- **Status:** IMPLEMENTACAO E VALIDACAO CONCLUIDAS

### Implementacao

- O `UPDATE` condicional de consumo em `InviteService._consume_invite()` usa `synchronize_session=False`, impedindo a avaliacao em Python da comparacao de `expires_at` pelo sincronizador ORM.
- A condicao continua sendo executada pelo banco e preserva `used_at IS NULL`, `revoked_at IS NULL` e `expires_at > now_utc`; o consumo permanece condicional e atomico.
- Os schemas `InviteOutput` e `CampaignInviteOutput` normalizam `expires_at` para UTC: datetimes ingenuos sao interpretados como UTC e datetimes conscientes sao convertidos para UTC.
- A serializacao de `expires_at` fica padronizada em ISO 8601 com indicacao UTC (`Z`).
- O achado #8 da auditoria consolidada (comparacao temporal inconsistente entre datetimes SQLite ingenuos e UTC conscientes) foi corrigido nesta microetapa.

### Validacao e limitacoes

- Testes direcionados em SQLite: `tests/test_invites.py` com 23 aprovados e `tests/test_spectator_invites.py` com 30 aprovados; total de **53 aprovados, 0 reprovados**.
- Suite completa: **201 aprovados, 0 reprovados, 0 ignorados**, com 314 warnings.
- `git diff --check` sem erros na validacao da implementacao.
- Os warnings sao principalmente de reflexao de indices de expressao SQLite e de deprecacoes de dependencias/adaptador.
- Validacao executada exclusivamente em SQLite; PostgreSQL e MySQL ainda nao foram validados.

## Microetapa 2.7.10 - Atualizacao documental e fechamento tecnico

- **Data:** 2026-12-01
- **Status:** CONCLUIDA

### Estado consolidado do bloco 2.7

- As microetapas 2.7.2 a 2.7.10 estao concluidas, preservados os estados, ressalvas e resultados historicos registrados para cada etapa.
- O achado #8 de timezone foi corrigido na Microetapa 2.7.9.
- A auditoria consolidada final do bloco 2.7 permanece pendente.
- A validacao registrada continua restrita a SQLite; nao se declara compatibilidade validada com PostgreSQL ou MySQL.

## Microetapa 2.7.11 - Registro da auditoria consolidada final

- **Data:** 2026-12-01
- **Status:** AUDITORIA CONCLUIDA; APROVADA COM RESSALVAS

### Resultado da auditoria

- A auditoria consolidada final das microetapas 2.7 foi realizada. Os achados anteriores #1 a #8 foram considerados corrigidos conforme evidencias de implementacao e testes verificadas na auditoria.
- Nao foram identificados defeitos confirmados que exijam reabertura das microetapas 2.7.2 a 2.7.9.
- O bloco 2.7 esta tecnicamente encerrado para o escopo implementado e validado em SQLite, com veredito **APROVADA COM RESSALVAS**.

### Novos pontos e limitacoes

- **AUD-2.7-N1 - Risco potencial de concorrencia:** pode haver corrida entre desativacao de usuario e aceite de convite/atribuicao de GM em PostgreSQL ou MySQL. O risco nao foi reproduzido nem confirmado como defeito; SQLite permanece como unico banco validado.
- **AUD-2.7-N2 - Exposicao HTTP:** os servicos de espectadores ainda nao possuem exposicao HTTP completa. Registrar como limitacao de escopo e requisito futuro da etapa de API.
- **AUD-2.7-N3 - Historico documental:** o status da Microetapa 2.7.8 “aguarda revisao tecnica” descrevia o estado naquele momento historico e nao representa o estado atual apos as etapas posteriores.
- PostgreSQL e MySQL nao foram validados; concorrencia multiprocesso tambem nao foi validada. Rotas HTTP completas para espectadores permanecem pendentes de etapa futura.

### Evidencias de testes preservadas

- A suite completa previamente executada apos a Microetapa 2.7.9 registrou **201 aprovados, 0 reprovados, 0 ignorados e 314 warnings**.
- Esses resultados sao historicos; os testes nao foram reexecutados durante a auditoria consolidada final.

## Microetapa 2.8 - API HTTP de espectadores

- **Data:** 2026-12-02
- **Status:** CONCLUIDA; REVISAO TECNICA APROVADA

### Implementacao

- A API permite ao Owner criar convite de espectador em `POST /api/campaigns/{campaign_id}/spectator-invites`; o aceite autenticado usa `POST /api/campaigns/{campaign_id}/spectator-invites/accept`.
- A revogacao de convite de espectador reutiliza a rota generica existente `DELETE /api/campaigns/{campaign_id}/invites/{invite_id}`.
- `GET /api/campaigns/{campaign_id}/spectators` lista espectadores com vinculo ativo, isolando a consulta pela campanha solicitada.
- As operacoes usam autenticacao e autorizacao existentes; mutacoes exigem CSRF. A listagem permite leitura conforme os papeis autorizados de Owner, Player e Spectator.
- A implementacao reutiliza os servicos existentes, preservando transacoes e auditoria. Nao foi criado endpoint HTTP para revogar um vinculo Spectator ativo; isso permanece fora do escopo desta microetapa.
- Arquivos de implementacao alterados: `campaigns.py`, `campaign_repository.py`, `campaign_service.py` e `test_campaign_participants.py`.

### Validacao e revisao tecnica

- Validacao registrada: **55 aprovados, 0 reprovados, 112 warnings**. A suite completa nao foi executada; estes numeros nao representam aprovacao da suite completa.
- Revisao tecnica final: **APROVADA**, sem defeitos confirmados. Os tres testes direcionados para criacao de convite, aceite e listagem de espectadores passaram.
- Melhorias opcionais: adicionar testes explicitos para Player e Spectator tentando criar convite e para usuario anonimo tentando listar espectadores.
- Nao se declara suporte validado a PostgreSQL ou MySQL.

## Etapa 3.1 - Arquitetura modular de IA e interacao narrativa

- **Status:** CONCLUIDA.
- A validacao final da etapa registrou **289 testes aprovados e 0 reprovados**.
- A interacao narrativa HTTP esta implementada em `POST /api/campaigns/{campaign_id}/sessions/{session_id}/interactions` e encaminha a geracao pelo orquestrador independente de provedor.
- Ollama com `gemma3:12b` permanece como alternativa de desenvolvimento. Gemini esta integrado, mas sua validacao operacional esta temporariamente suspensa apos resposta HTTP 503.
- A arquitetura mantem a IA responsavel pela narrativa e o backend como autoridade sobre regras mecanicas e estado.

## Etapa 3.2 - Nucleo de Regras do RPG

- **Status:** INICIADA; referencia: D&D 5e SRD 5.1 (2014).

### Microetapa 3.2.1 - Contratos e nucleo deterministico

- **Status:** CONCLUIDA.
- Criado `app/core/rules_engine/` com `Ability` (`STR`, `DEX`, `CON`, `INT`, `WIS`, `CHA`), `ability_modifier()` e `proficiency_bonus()`.
- O modificador usa divisao inteira com arredondamento para baixo; os atributos aceitam somente inteiros de 1 a 30. O bonus de proficiencia cobre os niveis 1 a 20 conforme as faixas do SRD.
- `DiceRoller` abstrai a fonte aleatoria: usa `SystemRandom` por padrao, permite fonte controlada injetada e valida tamanho e resultado do dado. Nenhum resultado fornecido pela IA e aceito como oficial.
- A microetapa nao adiciona modelos, migracoes, persistencia, combate, iniciativa, endpoints ou dependencias de provedores.
- `tests/test_rules_engine.py`: **72 aprovados, 0 reprovados**. Diagnosticos Pylance: nenhum problema nos arquivos criados.

### Microetapa 3.2.2 - Perfil mecanico de personagem

- Criado `CampaignCharacter` com identidade de campanha/Player, nome, nivel, seis atributos e timestamps. CA, pontos de vida, sessao, inventario, combate e transferencia permanecem fora do escopo.
- A migration `a93e7cb1d642` segue `d2e8a61b4c90` e cria FKs `RESTRICT`, unicidade por Player/campanha e constraints para nome, nivel e atributos. O downgrade recusa remover perfis existentes.
- `CharacterService` aplica o limite de quatro perfis, revalida conta e vinculo ativo dentro das transacoes de escrita e preserva o proprietario quando o Player fica inativo. Rotas permitem leitura a Owner/Player/Spectator ativos e escrita apenas ao Player proprietario.
- `tests/test_campaign_characters.py`: 7 aprovados, incluindo autorizacao, isolamento, constraints, concorrencia do limite e upgrade/downgrade em SQLite temporario.
- Testes de regressao de campanhas/autorizacao: 55 aprovados. Suite completa: **284 aprovados, 0 reprovados**.
- Diagnosticos Pylance nos arquivos Python alterados: nenhum problema. A suite registrou 336 warnings, incluindo avisos de reflexao SQLite, deprecacao Starlette/httpx e adaptador datetime do sqlite3.
