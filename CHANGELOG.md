## [2.10.3] - 2026-12-18

### Corrigido
- Não usa mais a razão social como se fosse o nome civil do titular de Empresário Individual.
- Só aceita contatos quando a própria fonte comprova telefone, empresa e cidade do lead; homônimos e resultados de outras cidades são descartados.
- Oculta resultados antigos de contatos que não passaram pela nova validação e informa quantos foram rejeitados.

## [2.10.2] - 2026-12-15

### Corrigido
- Reconhece a natureza jurídica `Empresário (Individual)` mesmo com parênteses e variações de acentuação.
- Usa também o código oficial `213-5` (`2135`) salvo nos dados complementares para identificar o titular e habilitar a pesquisa de contatos profissionais.

## [2.10.1] - 2026-12-15

### Corrigido
- Diferencia QSA com integrantes, Empresário Individual sem quadro societário e consulta em que a fonte não retornou QSA.
- Para Empresário Individual, identifica a razão social como referência inicial do titular e habilita pesquisa Gemini de contatos profissionais públicos mesmo sem QSA.
- Para outras naturezas sem QSA, deixa explícito que a fonte não retornou integrantes, sem concluir que não existam responsáveis.
- Mantém a pesquisa de contatos de sócios para sociedades com QSA.

## [2.10.0] - 2026-12-15

### Adicionado
- Assistente de conversa na ficha de prospecção com mensagens orientadas por etapa comercial.
- Copiloto Gemini sem Search Grounding para interpretar respostas coladas pelo usuário, sugerir respostas, perguntas de aprendizado e próximos passos.
- Registro persistente de interações comerciais em tabela SQLite separada: canal, etapa, mensagem, resposta, resultado, objeção, aprendizado e próxima ação.
- Pedido explícito de não contato marca o lead como **Não contatar**.
- Academia comercial com método consultivo de sete etapas, exemplos de objeções e métricas agregadas de interações e motivos de recusa.
- Acompanhamento futuro registrado apenas quando combinado com o lead.

### Privacidade e controle
- O sistema não envia mensagens automaticamente; o usuário revisa e envia.
- O copiloto não usa Search Grounding e depende da cota disponível da Gemini API.
- Interações são preservadas separadamente das observações gerais e dos dados cadastrais dos leads.

## [2.9.0] - 2026-12-15

### Alterado
- Ficha do CRM organizada em abas: Prospecção, Cadastro, Enriquecimento e Auditoria.
- Resumo de prospecção destaca oportunidade digital, decisores, canais profissionais e próxima ação, sem misturar dados técnicos.
- Adicionado filtro de oportunidade digital para separar empresas sem site cadastrado das empresas com site.
- Auditorias comerciais priorizam criação/melhoria de sites e presença no Google/IA quando sustentadas por evidências.
- Auditoria preliminar sem site passa a considerar contatos e presença digital já pesquisados e armazenados no CRM.
- Telefone comercial permanece distinto de contato direto do decisor e de WhatsApp confirmado.

### Preservação
- Nenhuma tabela ou lead existente foi removido; alterações de banco são aditivas e não exigem recriação do SQLite.

## [2.8.0] - 2026-12-15

### Alterado
- Removido Google Search Grounding das chamadas Gemini API para evitar a cota separada que retornava HTTP 429 em projetos sem acesso gratuito.
- A coleta de evidências passa a ser feita por Playwright em páginas públicas e resultados do Google; Gemini API sem ferramenta de pesquisa interpreta o conteúdo coletado.
- Pesquisa de contatos dos sócios também coleta páginas públicas antes de enviar evidências ao Gemini.
- URLs de origem permanecem associadas aos resultados para conferência.

### Limitações
- Gemini API continua sujeita aos limites gratuitos de chamadas e tokens.
- Coleta pública pode ser limitada por CAPTCHA, bloqueios, páginas dinâmicas ou alterações no Google.
- Sem evidência suficiente, o sistema não deve afirmar CNPJ ou contato como confirmado.

## [2.7.0] - 2026-12-15

### Adicionado
- Pesquisa de CNPJ e presença digital usando Gemini com Google Search grounding, exibindo evidências, fontes e consultas realizadas.
- Confirmação do CNPJ antes da validação cadastral e obtenção do QSA pela BrasilAPI.
- Pesquisa complementar de contatos profissionais públicos dos sócios identificados no QSA.
- Identificação de telefone profissional, e-mail, links profissionais e WhatsApp somente quando explicitamente publicado pela fonte.
- Pesquisa de site, Linktree, Beacons, Doctoralia, redes sociais e páginas de agendamento.
- Persistência local dos resultados e fontes da pesquisa Gemini.

### Privacidade e confiabilidade
- Não pesquisa CPF, endereço residencial ou telefone pessoal privado de sócios.
- Não presume que um número tenha WhatsApp sem evidência pública explícita.
- Resultados sem fontes verificáveis não devem ser considerados confirmados; CNPJ exige confirmação antes da consulta à BrasilAPI.
- Google Maps permanece independente para atualização dos dados comerciais do estabelecimento.

## [2.6.1] - 2026-12-15

### Corrigido
- Pesquisa de CNPJ no Google agora executa múltiplas variações de consulta e abre páginas dos resultados para localizar números que não aparecem nos snippets da busca.
- Links de resultados do Google no formato de redirecionamento são tratados antes da leitura das páginas.
- Falhas ou bloqueios de páginas individuais não interrompem a busca dos demais resultados nem a pesquisa independente no Google Maps.

### Observações
- A localização do CNPJ continua dependendo de o Google indexar páginas que publiquem o número e de essas páginas permitirem leitura automatizada.
- O CNPJ encontrado continua exigindo confirmação antes da consulta à BrasilAPI.

## [2.6.0] - 2026-12-15

### Adicionado
- Pesquisa automática de CNPJs no Google a partir do nome da empresa e da cidade, com seleção e confirmação do resultado antes da consulta à BrasilAPI.
- Fluxo integrado de confirmação cadastral/QSA e enriquecimento do Google Maps no cadastro do lead.

### Alterado
- Telefone comercial confirmado no Google Maps passa a atualizar o telefone existente no CRM, corrigindo números desatualizados.
- Site, endereço, perfil e demais dados do Maps continuam preservando valores já cadastrados quando não há confirmação explícita de atualização.

### Observações
- A extração do CNPJ depende dos trechos públicos retornados pelo Google e pode não encontrar resultados em todos os casos.
- A confirmação do usuário é necessária para evitar associar CNPJ de outra empresa.

# Changelog — ABMSOL Captura de Leads

## [2.5.0] — 2026-12-15

### Adicionado
- Botão único **Enriquecer cadastro completo** combina consulta BrasilAPI por CNPJ (incluindo QSA) e pesquisa do estabelecimento no Google Maps via Playwright.
- Resultados das duas fontes são apresentados para conferência antes da confirmação; correspondência do Maps escolhida pelo usuário.
- Dossiê complementar estruturado com porte, natureza jurídica, capital social, data de abertura, CNAEs secundários, detalhes cadastrais e endereço estruturado.
- Dados complementares persistidos em coluna JSON aditiva no SQLite e exibidos na ficha do lead.
- Campos ausentes ou fontes indisponíveis permanecem pendentes para pesquisa manual.

### Operação e segurança
- A consulta BrasilAPI requer CNPJ conhecido; sem CNPJ, essa parte fica pendente e a interface oferece pesquisa manual.
- O QSA é obtido na mesma consulta cadastral; não há busca de telefone pessoal de sócios.
- Migração aditiva: o banco SQLite existente não é recriado nem substituído.



## [2.4.1] — 2026-12-15

### Alterado
- Enriquecimento no CRM reutiliza Google Maps via Playwright, sem exigir Places API ou faturamento do Google Cloud.
- Candidatos são apresentados para seleção e confirmação explícita; dados existentes não são sobrescritos.
- Campos não encontrados e falhas ficam pendentes, com atalhos para pesquisa manual no Google, Maps e busca com IA.

### Operação
- A interface do Maps pode mudar ou limitar automações; nesses casos, a pesquisa fica pendente para conferência manual.
- A opção Places API da captura geral de leads permanece independente.



## [2.4.0] — 2026-12-14

### Adicionado
- Campos editáveis de CNPJ, razão social, nome fantasia, endereço, e-mail público, CNAE, situação cadastral e contatos profissionais dos responsáveis na ficha do CRM.
- Migração aditiva do SQLite para incluir os novos campos sem recriar ou substituir o banco existente.
- Consulta manual de CNPJ pela BrasilAPI, com dados cadastrais públicos, telefones empresariais publicados e QSA.
- Exibição prévia dos dados do CNPJ antes da aplicação; somente campos vazios são preenchidos automaticamente, preservando dados já existentes.
- Registro de fonte, data, resultado normalizado e campos aplicados no histórico de enriquecimento.
- Pesquisa opcional por nome e cidade via Google Places API (New), quando GOOGLE_PLACES_API_KEY está configurada; permite selecionar a correspondência antes de aplicar telefone comercial, site, perfil Maps, endereço e métricas.
- Atalho para pesquisa manual do CNPJ pelo nome e cidade.
- Histórico de consultas cadastrais visível na ficha da empresa.

### Alterado
- A busca do CRM também localiza por CNPJ e razão social.
- Importação de planilhas reconhece colunas de CNPJ, razão social, nome fantasia, endereço, e-mail público, CNAE e situação cadastral.
- Análises individuais e avaliação preliminar Gemini recebem os dados cadastrais enriquecidos, quando existentes.
- Campos comerciais, cadastrais e de contato passam a ser editáveis diretamente na ficha da empresa.

### Segurança e privacidade
- Consulta de CNPJ não tenta obter telefone pessoal privado de sócios.
- O QSA armazenado inclui nome, qualificação e datas societárias; CPF dos participantes não é persistido pelo módulo.
- Dados encontrados são apresentados para conferência; campos já preenchidos não são sobrescritos automaticamente.
- A pesquisa Google Places é manual e pode gerar cobrança conforme a configuração e o uso da conta Google Cloud.
- Fontes e datas de consulta ficam registradas para permitir conferência e atualização.

### Migração e operação
- Testes unitários iniciais para validação de CNPJ, formatação de telefone e normalização segura do QSA.
- Na primeira inicialização, o aplicativo adiciona as colunas ausentes e a tabela de histórico ao SQLite existente.
- Não apagar data/abmsol_crm.sqlite3, .env, .venv ou output/ durante a atualização.
- BrasilAPI não exige chave nesta integração; a consulta depende de o usuário informar o CNPJ. Google Places exige chave com Places API (New) habilitada e faturamento configurado.


## [2.3.2] — 2026-12-14

### Corrigido
- A avaliação preliminar não solicita ao Gemini que transcreva novamente a quantidade de avaliações; o modelo deve se referir à métrica sem reproduzir o número, evitando erros como 1.428 virar 142,8.
- Nota e quantidade de avaliações são exibidas diretamente a partir dos valores originais armazenados no CRM.
- A quantidade de avaliações é formatada como número inteiro na interface, preservando o valor de origem.
- Indicadores da avaliação preliminar são apresentados em métricas visuais individuais, com indicação explícita de “Não avaliado” quando não há evidência suficiente.
- Dados cadastrais/técnicos da avaliação preliminar são exibidos em texto simples, com quebras de linha reais, evitando renderização de tabela e sequências literais `\\n`.
- Reforçadas as instruções para não inferir autoridade, visibilidade, liderança ou relevância local apenas a partir de nota e quantidade de avaliações.

### Estabilidade
- Histórico de auditorias anteriores preservado; as correções não apagam nem sobrescrevem avaliações já registradas.
- Avaliação preliminar permanece separada da auditoria visual de sites e não realiza navegação externa.
- Interface e apresentação foram verificadas pelo usuário após atualização local; esta versão fecha o escopo da avaliação cadastral preliminar.


## [2.3.1] — 2026-12-14

### Corrigido
- Avaliação preliminar sem site cadastrado agora diferencia lacunas do CRM de problemas comprovados da empresa.
- Incluídos critérios próprios para avaliação cadastral, reputação informada, completude de contato e potencial de prospecção; notas sem evidência suficiente ficam como não avaliadas.
- Recomendações de serviços filtradas para o catálogo comercial atual da ABMSOL.
- Interface separa lacunas cadastrais de problemas observados em auditorias de sites.
- Dados cadastrais preliminares passam a ser exibidos em tabela legível, em vez de bloco JSON.
- Legenda de avaliação preliminar deixa de exibir “HTTP None”.

### Alterado
- Prompt da avaliação preliminar reforça que ausência de site no CRM não prova inexistência de site e proíbe inferências não sustentadas.
- Texto da seção de auditoria esclarece as duas modalidades de avaliação.

Todas as mudanças relevantes do projeto são registradas neste arquivo. As datas abaixo indicam quando a alteração foi consolidada na documentação; etapas antigas sem registro de commit foram agrupadas como histórico anterior.

O projeto segue o versionamento semântico como referência: mudanças de interface e documentação podem receber versões menores; mudanças incompatíveis de banco ou operação devem ser destacadas antes da publicação.

## [2.3.0] — 2026-12-14

### Adicionado
- Auditoria digital sob demanda dentro da ficha individual do CRM, sem incluir a auditoria na fila geral de 1.328 leads.
- Captura de screenshots desktop e mobile por Playwright/Chromium.
- Extração de título, meta description, idioma, headings, texto visível, quantidade de links/imagens/formulários, canonical, robots e links de contato identificáveis.
- Avaliação multimodal pelo Gemini com imagens desktop/mobile e dados extraídos da página.
- Diagnóstico estruturado com resumo, pontos fortes, problemas e evidências, impacto comercial, oportunidades, notas por critério, dados não verificados e serviços ABMSOL sugeridos.
- Histórico de auditorias por empresa em `site_audit_history`, preservando versões anteriores.
- Armazenamento local das capturas em `output/audits/`.
- Avaliação preliminar para empresas sem site cadastrado, usando somente os dados já existentes no CRM e deixando explícito que não houve navegação externa.

### Segurança e limites
- A auditoria aceita somente URLs HTTP/HTTPS públicas e bloqueia destinos locais/privados nas navegações e sub-recursos.
- A auditoria é iniciada manualmente pelo usuário na ficha do lead; não consome chamadas para todos os registros automaticamente.
- Esta versão não mede ranking do Google, Core Web Vitals, velocidade laboratorial, acessibilidade completa ou presença real nas respostas de IA. Esses módulos ficam para uma etapa posterior.

## [2.2.0] — 2026-12-14

### Corrigido
- Tratamento de HTTP 429 por esgotamento de cota com janela de recuperação longa.
- Leitura do cabeçalho `Retry-After`, dos detalhes `retryDelay` e de mensagens textuais do tipo `Please retry in 3h...`, incluindo segundos fracionários.
- Pausa global da fila quando o Google informa que a cota foi esgotada, evitando chamadas repetidas e falhas artificiais nas empresas seguintes.
- A tarefa que recebeu o 429 fica em espera até o instante indicado; não consome tentativas repetidamente durante a janela de cota.
- Estado e horário de retomada persistidos no SQLite e exibidos na central Gemini.
- O prazo de recuperação é preservado mesmo se o usuário pausar e depois reiniciar o processador.
- Retomada automática quando a janela termina, se o processo do painel continuar ativo; após reinício, a fila pode ser retomada sem perder o horário salvo.

### Operação
- A pausa por cota é diferente de falha definitiva. Não é necessário usar os botões de retentativa manual para um 429 de cota com prazo de recuperação.
- O painel precisa permanecer aberto e o computador ligado para a retomada automática. Se fechar, reabra o painel e clique em retomar; o agendamento é recuperado do banco.

## [2.1.0] — 2026-12-13

### Adicionado
- Ação **Retentar** individual para cada empresa com falha esgotada.
- Seleção múltipla de falhas com ação **Retentar selecionadas**.
- Ação **Retentar todas as falhas**, protegida por confirmação.
- Consulta dedicada das tarefas com falha, incluindo empresa, cidade, quantidade de tentativas, mensagem de erro e data da última atualização.

### Melhorado
- Retentativas manuais reabrem a tarefa existente da campanha, em vez de inserir uma nova tarefa para o mesmo lead.
- A tela Gemini concentra as ações operacionais e mantém a visualização principal de CRM e inteligência comercial separada.
- Documentação de uso, atualização e recuperação de falhas.

## [2.0.0] — 2026-12-13

### Adicionado
- Processador contínuo do Gemini em segundo plano, com fila persistida no SQLite.
- Priorização de leads já analisados antes dos leads ainda sem análise, para permitir reavaliação da base existente primeiro.
- Persistência de status da fila: pendente, em processamento, aguardando retentativa, concluída e falha.
- Controles para preparar a fila, iniciar/retomar e pausar o processamento.
- Indicadores de total na fila, concluídas, pendentes/aguardando, falhas esgotadas e tarefas em execução.
- Histórico de versões das análises na tabela `gemini_analysis_history`, preservando os campos anteriores antes de substituir o resultado atual.
- Registro do JSON novo retornado pelo Gemini para cada execução bem-sucedida do processador contínuo.
- Retentativas automáticas para HTTP 408, 429, 500, 502, 503 e 504 e falhas de conexão, com espera progressiva e limite de até três retentativas adicionais.
- Pausa entre chamadas e intervalo maior entre lotes para controlar o ritmo de consumo.
- Recuperação de tarefas marcadas como em processamento quando o aplicativo reinicia.

### Melhorado
- A fila evita inserir novamente a mesma combinação de campanha e lead.
- O progresso é gravado no banco, permitindo retomar após reiniciar o painel.
- A análise comercial do Gemini passou a orientar a recomendação para o catálogo de serviços da ABMSOL e a exigir distinção entre evidências e dados ausentes.
- A interface de processamento foi organizada como central operacional, mantendo os dados detalhados das empresas na tela principal.

### Observações operacionais
- O processador depende de o aplicativo estar aberto e o computador ligado; o banco preserva o progresso, mas não executa tarefas com o processo encerrado.
- Os intervalos são configurações conservadoras, não garantias de disponibilidade ou de cota do Google.
- O histórico guarda a versão anterior dos campos principais e o JSON da nova análise; não é um log completo de cada evento interno do Gemini.

## [1.x] — Histórico consolidado anterior a 2026-12-13

### Captura e pesquisa
- Aplicação local para pesquisa de empresas por cidade e segmento.
- Suporte a grupos de categorias configuráveis em `data/categorias.json`.
- Captura pelo Google Maps com Playwright.
- Modo alternativo de pesquisa por Google Places API.
- Inclusão de negócios com e sem site identificado.
- Exportação de capturas em CSV, XLSX e JSON, organizadas em `output/`.
- Interface de linha de comando em `main.py` e scripts auxiliares PowerShell.

### CRM e consolidação
- Banco local SQLite para consolidar a base de empresas.
- Importação inicial da planilha CRM quando o banco ainda está vazio.
- Sincronização das novas capturas com o CRM.
- Deduplicação de empresas usando identificadores e dados disponíveis.
- Campos para status, prioridade, próxima ação, observações, origem e datas.
- Exportação do CRM e rotinas de backup.

### Inteligência comercial com Gemini
- Integração com Google Gemini por chave configurada localmente em `.env`.
- Análise individual e em lotes.
- Geração de diagnóstico, pontuação preliminar, justificativa e mensagem de abordagem.
- Registro da data da última análise.
- Alertas e registro de falhas da API.

### Interface e compatibilidade
- Painel Streamlit com áreas separadas para captura, CRM, inteligência Gemini e exportação/backup.
- Ajuste de compatibilidade do Streamlit: substituição de `use_container_width=True` por `width="stretch"` nas tabelas afetadas.
- Melhorias no iniciador do Windows e orientações para recuperação de problemas com o ambiente virtual e pip.

## Convenções para próximas versões

Ao publicar uma mudança, registre:

- **Data e versão**.
- **Adicionado:** novas funcionalidades.
- **Alterado:** mudanças de comportamento ou interface.
- **Corrigido:** erros resolvidos.
- **Segurança/privacidade:** alterações que afetem dados ou credenciais.
- **Migração:** mudanças no SQLite, arquivos locais ou configuração.
- **Operação:** se exige atualizar dependências, recriar ambiente ou executar algum passo manual.

Nunca inclua neste arquivo chaves de API, dados de clientes, conteúdo do banco SQLite ou informações pessoais.
