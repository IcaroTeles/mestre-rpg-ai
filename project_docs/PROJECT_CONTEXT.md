# PROJECT_CONTEXT

## Objetivo

O Mestre RPG AI sera uma aplicacao web de RPG conduzida por IA, iniciada sobre D&D 5e SRD 5.1 (2014). Esta etapa implementa apenas a fundacao web, configuracoes, estado do servidor e integracao de diagnostico com Ollama.

## Tecnologias aprovadas

- Python 3.12
- FastAPI e Uvicorn
- HTTPX
- Pydantic Settings
- HTML, CSS e JavaScript
- Pytest
- SQLite
- SQLAlchemy 2.x
- Alembic

## Separacao das IAs

- Qwen-Coder 32B: gera e mantem codigo.
- Gemma 3 12B: motor narrativo futuro da aplicacao.
- O Gemma nunca sera autoridade sobre dados mecanicos.

## Arquitetura

A aplicacao utiliza FastAPI com lifespan, configuracao centralizada, cliente Ollama modular e frontend servido localmente. SQLite sera integrado posteriormente sem alterar o ponto de entrada ou a separacao dos modulos.

## Decisoes da Etapa 1

- Ollama permanece ligado apenas a `127.0.0.1`.
- A API web inicia independentemente da IA.
- Configuracoes sao carregadas por variaveis de ambiente e `.env`.
- Logs sao escritos em `data/logs/app.log`.
- A estrutura YAML em `configuration/settings.example.yaml` serve como referencia; nesta etapa o carregamento efetivo usa Pydantic Settings e `.env`.

## Auditoria e decisoes da Microetapa 2.1

- SQLite utiliza SQLAlchemy 2.x com um engine independente da camada HTTP.
- O banco usa `check_same_thread=False` em SQLite para compatibilidade assincrona.
- Conexoes SQLite ativam `PRAGMA foreign_keys=ON` e `PRAGMA busy_timeout=5000`.
- Bancos em disco usam WAL; bancos em memoria nao usam WAL.
- Existe um contexto somente leitura sem commit automatico e um contexto transacional explicito com commit ou rollback.
- A verificacao de banco da API usa uma rota sincronizada curta, sem bloquear o loop com tarefas extensas.
- O estado geral fica degradado quando o banco obrigatorio estiver indisponivel; Ollama permanece reportado separadamente.
- Alembic reutiliza a URL central do projeto ou uma URL temporaria fornecida pelo teste.

## Microetapa 2.2 - Usuarios

- E implementada uma entidade `User` com UUID, username, email, display_name, estado ativo e timestamps.
- Username e email sao normalizados em minusculas antes da persistencia.
- Validacoes usam Pydantic e restricoes SQLAlchemy/Alembic.
- Repositorio, servico e schemas possuem responsabilidades separadas.
- Desativacao e reativacao sao operacoes logicas explicitas.
- A funcionalidade nao contem login, senha, token, convite, permissao ou rota HTTP.
- A validacao de e-mail usa uma expressao regular basica para formato e normalizacao; nao garante conformidade RFC completa nem existencia da caixa.

## Microetapa 2.3 - Autenticacao

- Senhas sao protegidas com Argon2id por meio de `pwdlib`.
- Sessoes persistentes usam tokens aleatorios de 256 bits armazenados somente como SHA-256.
- O prazo absoluto de sessao e configuravel por `SESSION_DURATION_HOURS`.
- Cookies usam `mestre_session` com HttpOnly, SameSite=Lax e Secure em producao.
- CSRF usa token independente enviado em `X-CSRF-Token` e hash persistido na sessao.
- Operacoes sensiveis exigem Origin ou Referer confiavel configurado por `TRUSTED_ORIGINS`.
- Login inexistente usa verificacao Argon2 ficticia para reduzir diferenca temporal.
- Login publicamente exposto na rota HTTP existe somente para contas provisionadas internamente; nao existe cadastro publico nesta etapa.

## Microetapa 2.4 - Convites

- Convites sao individuais, de uso unico e armazenam somente o SHA-256 do token.
- Validade padrao configuravel de 48 horas.
- A criacao e revogacao administrativa permanecem internas; nao existe papel administrativo nesta etapa.
- A aceitação aceita cadastro publico apenas mediante convite valido.
- campaign_id prepara associacao futura sem criar tabela ou dependencia artificial de campanha.
- O aceite reutiliza UserService e AuthService dentro da mesma sessao transacional.
- O argumento booleano administrativo e apenas uma barreira interna, nao autorizacao real.
- Limitacao persistente de tentativas no aceite publico permanece pendente antes da exposicao externa.

## Microetapa 2.5.1 - Estrutura fundamental de campanhas

- `Campaign` armazena nome, descricao, Owner por chave estrangeira, estado, classificacao de duracao, duracao planejada da sessao, frequencia e datas de inicio/conclusao prevista.
- O estado inicial e `PREPARATION`; as transicoes do Owner sao inicio, pausa, retomada, encerramento e reabertura explicita de `ENDED` para `PREPARATION`.
- A reabertura e uma acao explicita do Owner e gera evento de auditoria. Campanhas encerradas sao preservadas e nao podem ser editadas ate serem reabertas.
- Criacao exige usuario existente e ativo. A identidade do Owner vem da sessao autenticada; endpoints mutaveis tambem verificam Origin/Referer e CSRF.
- A classificacao e `ONE_SHOT`, `SHORT`, `MEDIUM` ou `LONG`; a frequencia e `WEEKLY`, `BIWEEKLY`, `MONTHLY` ou `IRREGULAR`.
- A duracao planejada da sessao e persistida em minutos, limitada a 120-240, com padrao de 180 minutos. Duracao real nao e calculada porque ainda nao existem sessoes persistidas.
- Como nao havia infraestrutura de auditoria, foi criada a tabela de dominio `campaign_audit_events`; criacao, atualizacoes relevantes, transicoes e reabertura sao registradas na mesma transacao da alteracao.
- Tentativas de operacoes por nao-Owners sao registradas no logger `mestre_rpg` e rejeitadas pelo service.
- O limite tecnico total opcional e configuravel por `CAMPAIGN_MAX_TOTAL`; sem configuracao nao ha limite numerico. Nao foi criado painel, papel ou endpoint ADM nesta microetapa.
- `UserInvite.campaign_id` permanece opcional sem chave estrangeira, preservando convites antigos e adiando a associacao referencial para a microetapa de participantes.
- A API adiciona rotas autenticadas de criacao, consulta, edicao, transicao e consulta de auditoria. Nao adiciona participantes, sessoes, personagens, integracao narrativa ou exclusao de campanhas.

## Microetapa 2.5.2 - Participantes e convites de campanha

- `CampaignParticipant` representa somente a participacao ativa como Player; nao armazena Owner ou GM como papeis permanentes.
- Novos convites de campanha sao vinculados a uma campanha existente, finalidade `player`, uso unico e validade configuravel (48 horas por padrao). Convites antigos sem campanha continuam validos para compatibilidade.
- Somente o Owner pode criar/revogar convites ou remover Players. Players ativos e Owners podem ler apenas dados basicos da campanha e a lista de participantes; somente o Owner pode ler convites e auditoria.
- A aceitacao cria ou vincula o Player e consome o convite na mesma transacao. A vaga e revalidada sob `BEGIN IMMEDIATE` no SQLite e bloqueio da campanha nos demais dialetos; o limite e de quatro Players ativos.
- Somente `PREPARATION` e `ACTIVE` aceitam novos Players. `PAUSED` e `ENDED` rejeitam o aceite. Criar convites nao depende do estado.
- A criacao, aceitacao, revogacao, remocao e saida voluntaria sao registradas em `campaign_audit_events`.
- O Owner nao entra como Player nesta etapa. Designacao de GM por sessao e transferencia de Owner permanecem adiadas; convites nunca atribuem esses papeis.

## Microetapa 2.5.3 - Fundacao de autorizacao

- `User.is_admin` e uma flag persistida, nao recebida do cliente, com valor inicial `false`; nao foi criado fluxo HTTP de promocao administrativa.
- `AuthorizationService` valida a conta ativa no banco e resolve `ADM` independentemente de `OWNER` e `PLAYER`. O papel Owner vem de `Campaign.owner_user_id`; Player exige vinculo ativo em `CampaignParticipant`.
- A resolucao pode retornar papeis combinados, mas ADM nao concede acesso a campanhas automaticamente. `AuthorizationContext.require_any` nega por padrao, inclusive quando nenhum papel e exigido.
- Dependencias FastAPI reutilizaveis exigem Owner/Player para contexto de campanha ou ADM para operacoes administrativas. As rotas existentes ainda nao foram migradas para essa camada.
- Nenhum papel ou permissao de GM foi criado.

## Microetapa 2.6.1 - Persistencia de sessoes

- `CampaignSession` representa o registro persistente inicial de uma sessao de campanha; cada linha possui UUID, FK obrigatoria `campaign_id` e timestamps de criacao/atualizacao.
- Varias sessoes podem referenciar uma campanha. `ON DELETE RESTRICT` impede excluir campanhas com sessoes; a migracao `cc26e10a71bd` e reversivel.
- Nao foram introduzidos estados, participantes de sessao, permissoes, rotas ou servicos.

## Microetapa 2.6.2 - Ciclo de vida das sessoes

- Estados: `SCHEDULED`, `ACTIVE`, `PAUSED`, `COMPLETED` e `CANCELLED`. `SCHEDULED` e o padrao; `COMPLETED` e `CANCELLED` sao terminais.
- Transicoes: `SCHEDULED` para `ACTIVE` ou `CANCELLED`; `ACTIVE` para `PAUSED`, `COMPLETED` ou `CANCELLED`; `PAUSED` para `ACTIVE`, `COMPLETED` ou `CANCELLED`.
- `started_at` preserva a primeira ativacao; `paused_at` registra a pausa mais recente; `completed_at` e `cancelled_at` marcam a terminalizacao; `updated_at` e atualizado em toda transicao. Nao ha historico de eventos nesta etapa.
- As rotas de sessoes usam os guards centrais: Owner cria e transiciona sessoes da propria campanha; Owner e Player ativo consultam; ADM nao substitui esses papeis. Os registros sao buscados junto ao `campaign_id` para manter isolamento.

## Microetapa 2.6.3 - Designacao de GM por sessao

- `CampaignSession.gm_user_id` e opcional; a coluna permite no maximo um GM humano por sessao. A migracao `e236ac904b7d` adiciona FK para `users` com `RESTRICT`.
- Somente o Owner da campanha pode designar, substituir ou remover o GM. A consulta e permitida a Owner e Player ativo; o GM escolhido deve ser o Owner ativo ou um Player ativo daquela campanha.
- Designar um Player nao cria outro vinculo nem altera o limite de quatro Players; designar o Owner tambem nao cria vinculo de Player.
- Se um Player designado sair ou for removido, sua designacao e limpa atomicamente em todas as sessoes da campanha. O GM Owner permanece designado.
- GM nao e papel global e nao recebe privilegios especiais nesta microetapa.

## Microetapa 2.6.4 - Acesso dos Players as sessoes

- Owner e todos os Players ativos consultam as sessoes de sua campanha pelos guards centrais; listagem e detalhe sempre filtram por `campaign_id`.
- O acesso nao cria associacao individual entre Player e sessao. A desativacao do vinculo por remocao ou saida revoga imediatamente o acesso.
- O limite de quatro Players permanece no fluxo de participantes/convites; GM Player continua sendo contado por seu vinculo de campanha, e GM Owner nao cria vinculo.
- Testes de regressao confirmam acesso e revogacao, isolamento de campanhas e o limite inclusive sob concorrencia. Nenhuma alteracao de producao foi necessaria nesta etapa.

## Microetapa 2.6.6 - Desativacao de usuarios

- Desativar uma conta encerra todos os vinculos ativos de Player e remove suas designacoes de GM, em uma unica transacao; a vaga de Player fica disponivel e o acesso decorrente desses vinculos e revogado.
- `ended_at` e `CampaignSession.updated_at` registram as alteracoes. Campanhas, sessoes, propriedade e designacoes de outros usuarios permanecem intactas.
- A operacao tambem revoga as sessoes de autenticacao da conta. No SQLite, a transacao usa `BEGIN IMMEDIATE`.

## Microetapa 2.7.2 - Persistencia de espectadores

- `CampaignSpectator` armazena vinculo independente de Player, unico por campanha/usuario, com estado ativo, `joined_at` e `ended_at`. Revogar preserva a linha; uma futura reativacao pode reutiliza-la.
- A FK da campanha usa `CASCADE` e a do usuario usa `RESTRICT`; indices atendem consultas por campanha/estado e por usuario.
- Esta etapa adiciona somente modelo, migracao e testes; convites, autorizacao, servicos e rotas permanecem inalterados.

## Microetapa 2.7.3 - Convites de espectadores

- `UserInvite` suporta convites `player` e `spectator`; o convite de espectador e dirigido por e-mail normalizado a uma conta existente e ativa, persistindo `recipient_user_id`.
- A aceitacao exige correspondencia do usuario ativo com o destinatario, verifica o proposito/campanha/token, impede Owner e Player ativo da campanha e aceita Player de outra campanha.
- A aceitacao cria ou reativa apenas `CampaignSpectator` e consome o token atomicamente, sem criar `CampaignParticipant` ou ocupar vaga Player. Convites pendentes duplicados e vinculos ativos impedem novo convite.
- Somente Owner pode revogar o vinculo ativo; a linha e mantida com estado inativo e `ended_at`. A migracao `7b36a4e19c20` preserva convites Player e protege downgrade diante de convites ou vinculos de espectador existentes.
- Nenhuma rota ou guarda foi alterada nesta microetapa.

## Microetapa 2.7.4.1 - Autorizacao de espectadores

- `AuthorizationService.resolve()` reconhece `SPECTATOR` somente para vinculo ativo, conta ativa e campanha solicitada; esse papel nao implica Owner, Player, GM ou ADM.
- `require_campaign_read_access` permite leitura a Owner, Player ativo ou espectador ativo. Guardas de escrita continuam restritas a Owner/Player, e ADM nao recebe acesso implicito.
- Listagens e consultas de campanhas/sessoes aceitam espectadores; operacoes de escrita, auditoria, convites e administracao permanecem protegidas conforme as regras de autorizacao. A listagem inclui somente campanhas com vinculo ativo.
- Revogacao do vinculo ou desativacao da conta bloqueia novas autorizacoes. Nenhuma nova rota HTTP foi criada; foram modificados apenas os guards de autorizacao em rotas `GET` existentes (`GET /api/campaigns`, `GET /api/campaigns/{campaign_id}`, `GET /api/campaigns/{campaign_id}/participants`, `GET /api/campaigns/{campaign_id}/sessions`, `GET /api/campaigns/{campaign_id}/sessions/{session_id}` e `GET /api/campaigns/{campaign_id}/sessions/{session_id}/gm`) para permitir leitura por espectadores autorizados.

## Microetapa 2.7.5 - Integridade do ciclo de vida dos espectadores

- A desativacao de conta (`UserService.deactivate`) encerra todos os vinculos ativos em `CampaignSpectator` (`is_active=False`, `ended_at`) na mesma transacao, preservando o historico; a reativacao (`UserService.reactivate`) nao restaura os vinculos encerrados.
- A aceitacao de convite Player para a mesma campanha encerra automaticamente o vinculo ativo de espectador na mesma transacao e antes da ativacao do participante, evitando qualquer estado intermediario com ambos ativos.
- Convites Spectator permitem campanhas em `PREPARATION`, `ACTIVE` e `PAUSED` e bloqueiam campanhas em `ENDED` nos servicos, preservando inalteradas as regras de convites Player.
- A criacao de convite Spectator recusa Owner e Player ativo da mesma campanha (sem persistencia parcial) e continua permitindo Player ativo de outra campanha.
- Validacao realizada exclusivamente em SQLite (164 testes aprovados, 0 falhas, 292 warnings; aprovada tecnicamente apos auditoria independente). PostgreSQL e MySQL nao foram validados.

## Microetapa 2.7.6 - Cobertura HTTP de autorizacao e isolamento de espectadores

- Cobertura HTTP ampliada sem alteracoes em producao, rotas ou modelos: testes cobrem leitura por Owner, Player e Spectator (`require_campaign_read_access()` e rotas reais), bloqueios de escrita para Spectator, isolamento entre campanhas e sessoes, bloqueio de ADM sem vinculo (mantendo `require_adm`), desativacao/reativacao sem restauracao de vinculo e rejeicao de tokens Spectator nos endpoints de aceite Player.
- Validacao em SQLite: 170 testes aprovados, 0 falhas, 304 warnings; auditoria independente aprovada com ressalvas e aprovacao tecnica posterior, registrando melhorias opcionais nao bloqueantes (testar falsificacao de identidade em `/campaigns/{campaign_id}/read` e persistencia do vinculo no teste HTTP de aceite Player para novo usuario).

## Microetapa 2.7.7 - Consistencia dos eventos de auditoria de convites

- O evento `invite_revoked` em `InviteService.revoke_campaign_invite()` registra `invite_id`, `purpose` e `recipient_user_id` com valores reais do convite revogado (`recipient_user_id` como string quando existente e `None` quando ausente), na mesma transacao da revogacao; operacoes rejeitadas nao geram eventos e `revoke_invite()` administrativo permaneceu inalterado.
- Validacao em SQLite: 96 testes aprovados, 0 falhas, 184 warnings; auditoria independente aprovada com ressalvas e aprovacao tecnica posterior, registrando melhorias opcionais nao bloqueantes (injecao de falha na persistencia do evento de auditoria e teste explicito de idempotencia na repeticao da revogacao).

## Microetapa 2.7.9 - Consistencia temporal dos convites

- `InviteService._consume_invite()` executa o `UPDATE` condicional com `synchronize_session=False`; os filtros `used_at IS NULL`, `revoked_at IS NULL` e `expires_at > now_utc` permanecem no banco, preservando consumo condicional e atomico.
- `InviteOutput` e `CampaignInviteOutput` normalizam `expires_at` para UTC: datetimes ingenuos sao interpretados como UTC, datetimes conscientes sao convertidos para UTC e a serializacao usa o sufixo `Z`.
- O achado #8 (comparacao temporal inconsistente entre datetimes SQLite ingenuos e UTC conscientes) foi corrigido.
- Testes direcionados em SQLite: `tests/test_invites.py` (23 aprovados) e `tests/test_spectator_invites.py` (30 aprovados), total de 53 aprovados e 0 reprovados. Suite completa: 201 aprovados, 0 reprovados, 0 ignorados e 314 warnings.
- Os warnings sao principalmente de reflexao de indices SQLite e de deprecacoes de dependencias/adaptador. PostgreSQL e MySQL ainda nao foram validados; nao se declara compatibilidade com bancos nao testados.

## Auditoria consolidada final e estado do bloco 2.7 (ate 2.7.11)

- O achado #4 (registro historico da alteracao dos guards em rotas `GET` existentes na 2.7.4.1) foi tratado na Microetapa 2.7.8.
- A auditoria consolidada final foi realizada com veredito **APROVADA COM RESSALVAS**. Os achados anteriores #1 a #8 foram considerados corrigidos conforme evidencias de implementacao e testes verificadas.
- As microetapas 2.7.2 a 2.7.11 estao tecnicamente concluidas para o escopo implementado e validado em SQLite, mantendo os status e ressalvas historicos registrados para cada microetapa. Nao foram identificados defeitos confirmados nesse escopo que exijam reabertura das microetapas 2.7.2 a 2.7.9.
- Todos os resultados de testes do bloco 2.7 referem-se exclusivamente a SQLite; PostgreSQL e MySQL nao foram validados.
- O achado #8 (comparacao temporal inconsistente entre datetimes SQLite ingenuos e UTC conscientes) foi corrigido na Microetapa 2.7.9.
- **AUD-2.7-N1:** risco potencial, nao reproduzido nem confirmado como defeito, de concorrencia entre desativacao de usuario e aceite de convite/atribuicao de GM em PostgreSQL ou MySQL. Concorrencia multiprocesso nao foi validada.
- **AUD-2.7-N2:** a exposicao HTTP completa dos servicos de espectadores permanece como limitacao de escopo e requisito futuro da etapa de API.
- **AUD-2.7-N3:** o status “aguarda revisao tecnica” da Microetapa 2.7.8 e historico, referente ao estado daquele momento, e nao representa o estado atual.
- As melhorias opcionais das auditorias 2.7.5, 2.7.6 e 2.7.7 nao constituem defeitos confirmados. A validacao da suite completa permanece como evidencia historica: 201 aprovados, 0 reprovados, 0 ignorados e 314 warnings; os testes nao foram reexecutados durante a auditoria final.

## Microetapa 2.8 - API HTTP de espectadores

- O Owner cria convite de espectador por `POST /api/campaigns/{campaign_id}/spectator-invites`; o destinatario autenticado aceita por `POST /api/campaigns/{campaign_id}/spectator-invites/accept`.
- Convites de espectador sao revogados pela rota generica existente `DELETE /api/campaigns/{campaign_id}/invites/{invite_id}`. A listagem de espectadores ativos e feita por `GET /api/campaigns/{campaign_id}/spectators`, filtrada pelo identificador da campanha e por vinculo ativo.
- Autenticacao e autorizacao seguem os guards existentes; mutacoes requerem CSRF. A listagem admite Owner, Player e Spectator autorizados. Os endpoints reutilizam os servicos existentes, preservando transacoes e auditoria.
- Arquivos de implementacao alterados: `campaigns.py`, `campaign_repository.py`, `campaign_service.py` e `test_campaign_participants.py`.
- Validacao registrada: 55 aprovados, 0 reprovados e 112 warnings; a suite completa nao foi executada. Revisao tecnica final **APROVADA**, sem defeitos confirmados; tres testes direcionados passaram.
- Melhorias opcionais de cobertura: testar explicitamente Player e Spectator tentando criar convite e usuario anonimo tentando listar espectadores.
- A revogacao de vinculo Spectator ativo permanece sem endpoint HTTP e fora do escopo desta microetapa.
- A validacao registrada nao declara suporte a PostgreSQL ou MySQL.

## Etapa 3.1 - Arquitetura modular de IA e interacao narrativa

- **Status:** CONCLUIDA. Validacao final registrada: 289 testes aprovados e 0 reprovados.
- A arquitetura modular permite selecionar Gemini ou Ollama por configuracao; a interacao narrativa usa o orquestrador independente de provedor.
- O endpoint `POST /api/campaigns/{campaign_id}/sessions/{session_id}/interactions` esta implementado. A IA produz narrativa; o backend permanece autoridade sobre mecanicas e estado.
- Ollama com `gemma3:12b` e o provedor alternativo de desenvolvimento. Gemini esta integrado; sua validacao operacional esta temporariamente suspensa apos resposta HTTP 503.

## Etapa 3.2 - Nucleo de Regras do RPG

- **Status:** INICIADA; escopo fundamentado no D&D 5e SRD 5.1 (2014).
- O nucleo de regras deve ser deterministico, independente de banco e provedores de IA, e manter separado o estado mecanico da narrativa.

### Microetapa 3.2.1 - Contratos e nucleo deterministico

- **Status:** CONCLUIDA.
- Criado `app/core/rules_engine/` com os seis atributos, calculo validado do modificador de atributo e bonus de proficiencia por nivel.
- `DiceRoller` usa `SystemRandom` por padrao e aceita fonte aleatoria injetada para testes; rejeita tamanhos, tipos e resultados fora dos limites. Resultados do modelo nao sao entrada oficial do contrato.
- A implementacao e pura em relacao a banco, endpoints e provedores de IA; nao cria personagens, migracoes, combate ou iniciativa.
- Testes direcionados: 72 aprovados, incluindo validacao de entradas e rolagem controlada.

### Microetapa 3.2.2 - Perfil mecanico de personagem

- `CampaignCharacter` persiste um perfil por Player/campanha, com nivel, seis atributos e timestamps; nao inclui CA, pontos de vida, sessao, inventario ou combate.
- Nivel e atributos sao inteiros protegidos por constraints no banco. Uma campanha aceita no maximo quatro perfis, e cada Player pode possuir somente um perfil por campanha.
- A identidade do proprietario vem da sessao autenticada. Criacao e edicao revalidam a conta e o vinculo ativo de Player dentro da transacao; leitura permite Owner, Player e Spectator ativos, sem privilegio implicito para ADM.
- As FKs usam `RESTRICT`; o downgrade recusa remover a tabela enquanto houver perfis. Desativacao ou saida do Player nao transfere nem apaga o perfil.
- API em `/api/campaigns/{campaign_id}/characters`; perfis pertencem a campanha e nao sao associados a sessoes.
