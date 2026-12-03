# Mestre RPG AI
### Um mestre de RPG assistido por IA, com regras sob controle do sistema.

O **Mestre RPG AI** é um projeto de plataforma web para conduzir campanhas de RPG de mesa com apoio de inteligência artificial. A proposta combina narrativa gerada por IA, gerenciamento de campanhas e jogadores e um núcleo determinístico de regras — para que a IA ajude a contar a história sem se tornar a autoridade sobre as regras ou os dados do jogo.

> **Status:** projeto em desenvolvimento ativo. Ainda é um protótipo; não está pronto para produção nem para receber campanhas reais.

---

## Visão do projeto

A experiência desejada é permitir que um grupo organize uma campanha privada, convide participantes e jogue em sessões conduzidas por um mestre narrativo baseado em IA.

Os princípios centrais são:

- **Narrativa com IA:** interpreta ações e produz respostas narrativas contextualizadas.
- **Regras determinísticas:** o backend valida mecânicas, cálculos, permissões e alterações oficiais do jogo.
- **Campanhas privadas:** acesso por convite, com papéis e permissões explícitos.
- **Multiplayer:** Owner, Players e Spectators com capacidades diferentes.
- **Histórico persistente:** interações e mensagens associadas às sessões.
- **Arquitetura modular:** provedores e modelos de IA substituíveis sem acoplar as regras do jogo a um fornecedor.

## Princípio arquitetural

A IA é responsável pela **narração**, não pela autoridade do jogo.

O backend deve validar ações, aplicar regras, controlar permissões e persistir o estado oficial. Uma resposta gerada pela IA não pode, por si só, alterar atributos, inventário, pontos de vida, resultados de combate, participantes ou estado de uma campanha.

Essa separação é uma das decisões fundamentais do projeto.

## Funcionalidades em desenvolvimento

O escopo está sendo construído em microetapas, com testes e migrações incrementais.

| Área | Direção funcional |
|---|---|
| Contas e acesso | Autenticação, sessões e convites individuais |
| Campanhas | Criação, participantes, estados e isolamento entre campanhas |
| Papéis | Owner, Player e Spectator, com permissões específicas |
| Sessões | Ciclo de vida e designação opcional de GM humano |
| Interação narrativa | Envio de ações, geração de respostas e histórico persistente |
| Interface | Área web para campanhas, sessões, histórico e interação |
| Contexto de IA | Gerenciamento do contexto e abstração de provedores |
| Regras de RPG | Núcleo determinístico e perfil mecânico de personagem |

### Regras de referência

A primeira implementação de regras utiliza como referência o **D&D 5e SRD 5.1 (2014)**. O núcleo mecânico está sendo desenvolvido para manter cálculos e validações no backend, independentemente do provedor de IA.

## Tecnologias

- **Backend:** Python 3.12, FastAPI
- **Persistência:** SQLite, SQLAlchemy e Alembic
- **Frontend:** HTML, CSS e JavaScript
- **IA:** arquitetura de provedores intercambiáveis, com integração Gemini e alternativa local via Ollama
- **Testes:** pytest
- **Ambiente de desenvolvimento:** Windows e Python virtual environment

As tecnologias e integrações podem evoluir durante o desenvolvimento.

## Arquitetura em alto nível

```text
Interface Web
    |
    v
API / Backend (FastAPI)
    |
    +---- Autenticação e autorização
    |
    +---- Campanhas, participantes e sessões
    |
    +---- Núcleo determinístico de regras
    |
    +---- Serviços narrativos
              |
              v
         Orquestrador de IA
              |
         +---- Gemini
         |
         +---- Ollama (provedor alternativo)

Persistência: SQLAlchemy + Alembic + SQLite
```

A arquitetura separa responsabilidades para permitir evolução do motor de regras, da interface e dos provedores de IA sem transformar a camada narrativa em fonte de verdade dos dados.

## Estado do repositório

O desenvolvimento é organizado em branches e microetapas. **A branch `main` ainda representa a baseline pública inicial**; parte significativa do trabalho mais recente está em branches de desenvolvimento locais e ainda não foi publicada ou integrada ao branch padrão.

Por isso, o conteúdo deste README apresenta a visão, as decisões arquiteturais e o escopo do projeto, mas não significa que todas as funcionalidades descritas estejam disponíveis na branch `main`.

Não use o estado atual do repositório como uma distribuição pronta para instalação ou execução em produção.

## Segurança e privacidade

Segurança é requisito de arquitetura, não uma etapa final. O desenvolvimento considera:

- autorização validada no backend em cada operação;
- isolamento de dados entre campanhas;
- convites individuais e de uso limitado;
- sessões autenticadas e proteção contra requisições indevidas;
- IA sem autoridade para alterar diretamente o estado oficial do jogo;
- provedores locais não expostos diretamente à internet;
- cuidado para não registrar prompts, credenciais ou conteúdo privado em logs.

Antes de qualquer teste externo ou implantação, ainda serão necessárias validações operacionais, endurecimento de segurança, estratégia de backup, observabilidade e testes em ambiente de implantação.

## Instalação e execução

**Ainda não há um procedimento de instalação publicado e validado para usuários externos.** Durante o desenvolvimento, a aplicação é executada em ambiente Python isolado e depende de configuração local dos serviços e do provedor de IA.

Um guia de instalação será incluído quando o fluxo de configuração, migração e inicialização estiver estabilizado.

## Contribuição

Neste estágio, o projeto está em desenvolvimento individual e sua arquitetura ainda está evoluindo. Sugestões e apontamentos podem ser registrados por meio das Issues do repositório. Mudanças de arquitetura, regras de jogo e segurança devem ser discutidas antes de implementação.

## Licença

O repositório ainda não declara uma licença de software. Até que um arquivo de licença seja adicionado, não presuma permissão para reutilizar, redistribuir ou comercializar o código.

---

**Mestre RPG AI** — tecnologia para apoiar a narrativa; regras e estado do jogo permanecem sob controle do sistema.
