# ABMSOL — Captura de Leads, CRM e Inteligência Comercial

Aplicação local para pesquisar empresas, consolidar oportunidades comerciais, organizar o relacionamento no CRM e apoiar a qualificação de leads com o Google Gemini.

> **Estado do projeto:** a aplicação é executada localmente no Windows. O banco SQLite e as credenciais ficam na máquina do usuário; não devem ser enviados ao repositório.

## Índice

- [Visão geral](#visão-geral)
- [Funcionalidades](#funcionalidades)
- [Instalação no Windows](#instalação-no-windows)
- [Configuração](#configuração)
- [Atualização sem perder dados](#atualização-sem-perder-dados)
- [Como usar a análise contínua](#como-usar-a-análise-contínua)
- [Fila, retentativas e histórico](#fila-retentativas-e-histórico)
- [Arquivos e dados locais](#arquivos-e-dados-locais)
- [Cuidados com os dados e a IA](#cuidados-com-os-dados-e-a-ia)
- [Solução de problemas](#solução-de-problemas)
- [Histórico de versões](#histórico-de-versões)

## Visão geral

O projeto reúne quatro etapas do fluxo comercial:

1. **Captura:** pesquisa empresas por cidade e segmento usando Google Maps/Playwright ou Google Places API.
2. **Consolidação:** evita duplicidades e mantém os registros no banco local.
3. **CRM:** permite acompanhar status, prioridade, próxima ação e observações.
4. **Inteligência comercial:** usa o Gemini para gerar diagnóstico preliminar, potencial comercial, justificativa e mensagem de abordagem.

O foco da inteligência comercial é identificar oportunidades que possam se relacionar aos serviços da ABMSOL, sem inventar evidências nem prometer resultados que dependem de fatores externos.

## Correção 2.10.2 — Empresário Individual

A identificação do titular considera a descrição da natureza jurídica e o código oficial `213-5`, inclusive quando a fonte retorna a descrição como `Empresário (Individual)`. Isso permite habilitar a pesquisa de contatos profissionais públicos mesmo quando a BrasilAPI não retorna QSA.

## Funcionalidades

### Captura de empresas

- Pesquisa por cidade e por grupos de segmentos.
- Categorias configuráveis em `data/categorias.json`.
- Modo Google Maps com Playwright.
- Modo Google Places API, quando configurado.
- Captura de empresas com e sem site identificado.
- Exportação de resultados em CSV, XLSX e JSON.
- Organização dos arquivos gerados por cidade em `output/`.

A ausência de um site nos dados capturados não prova que a empresa não tenha site. É um dado a confirmar antes de qualquer abordagem.

### CRM local

- Banco SQLite local.
- Importação inicial da planilha consolidada quando o banco ainda está vazio.
- Captura integrada ao CRM.
- Deduplicação por identificadores e dados disponíveis.
- Acompanhamento de status, prioridade, próxima ação e observações.
- Exportação do CRM e backup.

### Enriquecimento cadastral e contatos

O botão **Enriquecer cadastro completo** executa, em um único fluxo, a consulta BrasilAPI pelo CNPJ (incluindo o QSA retornado pela mesma consulta) e a pesquisa da empresa no Google Maps via Playwright. Os resultados são apresentados para conferência e só são gravados após confirmação. Se uma fonte falhar ou não retornar determinado campo, ele fica pendente para pesquisa manual. O dossiê complementar preserva porte, natureza jurídica, capital social, data de abertura, CNAEs secundários, detalhes da situação cadastral, códigos públicos e endereço estruturado. As observações comerciais continuam separadas para anotações livres.

Na ficha individual do CRM, o bloco **Dados comerciais e cadastrais** permite editar diretamente CNPJ, razão social, nome fantasia, telefone comercial, site, perfil Google/Maps, endereço, e-mail público, atividade principal, situação cadastral e contatos profissionais de responsáveis.

O módulo **Enriquecimento cadastral por CNPJ** consulta a BrasilAPI (`/api/cnpj/v1/{cnpj}`), que disponibiliza dados cadastrais públicos e QSA. A consulta exige que o CNPJ seja conhecido; ela não localiza automaticamente o CNPJ pelo nome da empresa. A interface oferece um atalho de pesquisa por nome e cidade para ajudar a encontrar o número antes da consulta. Os resultados são exibidos para conferência e só são aplicados quando o usuário confirma. Campos já preenchidos não são sobrescritos. O QSA guarda nome, qualificação e datas societárias, sem armazenar CPF dos participantes.

O bloco **Pesquisar empresa e contato comercial no Google Maps** usa Google Places API (New), quando GOOGLE_PLACES_API_KEY está configurada e a API está habilitada no projeto Google Cloud. A pesquisa por nome e cidade pode retornar telefone comercial público, site, perfil Maps, endereço e métricas do local. A chamada é manual e pode gerar cobrança conforme os campos solicitados e o plano Google Cloud. O usuário escolhe a correspondência correta e confirma a aplicação; dados existentes não são sobrescritos.

O histórico registra fonte, data da consulta e campos aplicados. O Gemini pode usar os dados enriquecidos em novas análises, mas a consulta cadastral e a pesquisa Places não fornecem, por si só, celular pessoal de sócio. O QSA identifica participantes e qualificações; contato individual só deve ser registrado quando publicado para uso profissional e com origem documentada. Dados públicos podem estar desatualizados e devem ser conferidos antes da prospecção.
### Pesquisa pública com Gemini e Google Search

Na ficha do lead, o enriquecimento inteligente usa Gemini com Google Search grounding para pesquisar CNPJ, evidências de correspondência e presença digital pública. Os resultados incluem fontes e precisam ser conferidos antes de consultar a BrasilAPI. A BrasilAPI valida o CNPJ e retorna o QSA.

Após obter o QSA, o usuário pode solicitar uma segunda pesquisa Gemini por contatos profissionais publicamente divulgados dos sócios: telefone comercial, WhatsApp somente quando a fonte o identifica explicitamente, e-mail profissional e perfis ou páginas profissionais. A pesquisa também procura site, Linktree, Beacons, Doctoralia, redes sociais e páginas de agendamento. Não busca CPF, endereço residencial nem telefone pessoal privado, e não infere WhatsApp apenas pelo número. Fontes e resultados são armazenados no cadastro local.

O Google Maps continua sendo uma fonte separada para telefone comercial, site, perfil, endereço e avaliações do estabelecimento. A pesquisa fundamentada depende de disponibilidade e permissões da Gemini API; resultados sem fonte verificável não devem ser tratados como confirmados.

### Análise com Gemini

- Análise individual ou em lotes pela interface.
- Diagnóstico, oportunidade, serviço recomendado, pontuação preliminar, confiança, dados faltantes, justificativa, mensagem e pergunta de descoberta.
- A análise usa os dados já cadastrados no CRM.
- A pontuação representa potencial comercial preliminar; não é uma métrica oficial de SEO, posição no Google ou garantia de conversão.

### Auditoria digital sob demanda no CRM

Na ficha individual de cada lead, a seção **Auditoria digital do site** permite solicitar uma avaliação somente quando a empresa estiver em consideração para prospecção.

Para empresas com site cadastrado:
- Abre o site com Chromium/Playwright.
- Captura versões desktop e mobile.
- Extrai título, meta description, idioma, headings, texto visível, links, formulários e chamadas de contato identificáveis.
- Envia as capturas e os dados extraídos ao Gemini para avaliação visual e de conteúdo.
- Registra resumo, pontos fortes, problemas com evidências, oportunidades, critérios avaliados, dados não verificados e serviços ABMSOL sugeridos.
- Preserva cada execução no histórico da empresa e guarda as imagens em `output/audits/`.

Para empresas sem site cadastrado:
- Permite uma avaliação preliminar com os dados já existentes no CRM (perfil Google/Maps, telefone, avaliações, segmento e observações).
- Essa modalidade não navega na web e não prova que a empresa não tenha site; apenas aponta o que está ou não cadastrado.

A auditoria não mede posição orgânica/local no Google, Core Web Vitals, velocidade laboratorial, acessibilidade completa nem menções em respostas de IA. Esses itens exigem verificações específicas e devem ser tratados em módulos posteriores. A avaliação visual é indicativa, não substitui auditoria técnica especializada.

### Processamento contínuo

A aba **Inteligência Gemini** também funciona como central de processamento:

- Preparar a fila de análise.
- Iniciar ou retomar o processador em segundo plano.
- Pausar o processamento.
- Acompanhar concluídas, pendentes, aguardando retentativa e falhas esgotadas.
- Consultar atividade recente e detalhes dos erros.
- Retentar uma empresa individualmente.
- Selecionar várias empresas para retentativa.
- Retentar todas as falhas, com confirmação.

A fila é persistida no SQLite. Se o painel ou o computador for fechado, as tarefas e o progresso permanecem no banco; ao reabrir o painel, o usuário pode iniciar/retomar o processador. O processamento em si não continua com o computador desligado ou com o processo encerrado.

## Instalação no Windows

1. Baixe ou clone o repositório.
2. Extraia o projeto em uma pasta permanente.
3. Execute `ABRIR_PAINEL.bat`.
4. Na primeira execução, o iniciador prepara o ambiente virtual e instala as dependências necessárias.
5. Mantenha a janela do terminal aberta enquanto utiliza o painel.

Para encerrar, feche o processo do painel ou a janela do terminal.

O iniciador usa o script `abrir_painel.ps1`. Se o Windows bloquear a execução, execute o arquivo `ABRIR_PAINEL.bat` novamente ou confira as instruções de segurança do Windows para scripts locais.

## Configuração

### Arquivo .env

Crie um arquivo chamado `.env` na pasta raiz, usando `.env.example` como referência. Não versione nem compartilhe esse arquivo.

Variáveis opcionais:

```dotenv
GOOGLE_PLACES_API_KEY=
GEMINI_API_KEY=
GEMINI_MODEL=gemini-2.5-flash
```

- `GOOGLE_PLACES_API_KEY`: chave para o modo Places API.
- `GEMINI_API_KEY`: chave para análises com Gemini.
- `GEMINI_MODEL`: modelo Gemini utilizado pelo processador; se omitido, o código usa `gemini-2.5-flash`.

Crie e gerencie a chave do Gemini no [Google AI Studio](https://aistudio.google.com/apikey). Respeite os limites de requisições e a política de uso da sua conta Google.

### Places API

Para usar a Places API:

1. Ative Places API (New) no Google Cloud.
2. Crie uma chave de API.
3. Configure `GOOGLE_PLACES_API_KEY` no `.env`.

O modo de pesquisa via Google Maps/Playwright permanece disponível sem essa chave, sujeito às mudanças da interface e às limitações do próprio Google Maps.

## Testes automatizados

Com o ambiente virtual ativado, execute na pasta raiz:

```powershell
python -m unittest discover -s tests
```

Os testes cobrem validação/normalização de CNPJ, formatação de telefone e o tratamento mínimo do QSA sem persistir CPF.

## Atualização sem perder dados

As atualizações normais do código não exigem importar novamente o CRM nem recriar o ambiente virtual.

Antes de atualizar:

1. Feche o painel.
2. Faça uma cópia de segurança de `data/abmsol_crm.sqlite3` e do arquivo `.env`.
3. Atualize os arquivos de código do projeto.
4. **Preserve** o banco SQLite, o `.env`, a pasta `.venv` e os arquivos de `output/`.
5. Inicie novamente com `ABRIR_PAINEL.bat`.

Não substitua o banco por uma cópia vazia ou por um banco incluído em outro pacote. As migrações da aplicação criam as tabelas auxiliares necessárias no banco existente.

Se uma atualização alterar `requirements.txt`, pode ser necessário instalar ou atualizar dependências. Não apague `.venv` automaticamente; primeiro confira as instruções específicas da versão.

## Como usar a análise contínua

Na aba **Inteligência Gemini**:

1. Defina a cidade ou selecione **Todas**.
2. Escolha o tamanho do lote. O padrão conservador é **5 empresas**.
3. Clique em **Preparar fila completa**.
4. Confira os totais e clique em **Retomar / iniciar análise contínua**.
5. Acompanhe o andamento na mesma tela.
6. Use **Pausar processamento** para solicitar a pausa. A chamada que já estiver em andamento pode terminar antes da pausa ser efetivada.

A fila padrão da campanha `abmsol_gemini_v2` dá prioridade aos leads que já possuem `analisado_em`; depois processa os leads ainda sem análise. A fila evita inserir duas vezes o mesmo lead na mesma campanha.

### Ritmo inicial

A configuração conservadora implementada é:

- 5 análises bem-sucedidas por lote;
- 8 segundos entre chamadas;
- 90 segundos de pausa entre lotes;
- até 3 retentativas adicionais para erros temporários reconhecidos.

Esses intervalos reduzem a velocidade de consumo, mas não garantem disponibilidade nem eliminam os limites de cota do Google. Os limites variam conforme modelo, projeto, conta e política do provedor.

## Fila, retentativas e histórico

### Retentativas automáticas

O processador agenda novas tentativas para respostas HTTP temporárias reconhecidas: 408, 429, 500, 502, 503 e 504, além de falhas de conexão. A espera aumenta progressivamente, com limite máximo por intervalo. O limite configurado é de quatro tentativas totais: uma inicial e até três adicionais.

Falhas que não se enquadram nesses casos, ou que esgotam as tentativas, ficam com status de falha para análise manual.

### Retentativas manuais

Na lista de falhas:

- **Retentar:** reabre apenas a tarefa daquela empresa.
- **Retentar selecionadas:** reabre somente as empresas marcadas.
- **Retentar todas as falhas:** reabre todas as falhas esgotadas após confirmação.

As ações reutilizam a tarefa existente, sem criar uma segunda linha para o mesmo lead na mesma campanha. O registro do erro é mantido até uma nova execução atualizar o estado.

### Histórico de análises

Antes de substituir o resultado atual de um lead, o processador grava uma cópia dos campos anteriores e o novo JSON retornado pelo Gemini na tabela `gemini_analysis_history`. Isso permite preservar versões anteriores das análises contínuas.

## Arquivos e dados locais

| Caminho | Finalidade |
|---|---|
| `app.py` | Interface Streamlit, CRM e integração das telas |
| `gemini_worker.py` | Fila, processamento contínuo, retentativas e histórico |\n| `site_audit.py` | Auditoria visual/técnica sob demanda e histórico por empresa |
| `main.py` | Interface de linha de comando |
| `src/` | Configurações, modelos, captura e exportação |
| `data/categorias.json` | Grupos e categorias de pesquisa |
| `data/abmsol_crm.sqlite3` | Banco local principal (criado na execução) |
| `.env` | Chaves e configurações locais; não versionar |
| `output/` | Arquivos de captura e exportações |

O banco pode conter dados comerciais e de contato. Mantenha-o fora do repositório público e faça backups em local protegido.

## Cuidados com os dados e a IA

- Use os dados de contato para finalidades comerciais legítimas e respeite a LGPD.
- Ofereça um meio simples para a pessoa não receber novos contatos.
- Não publique chaves de API, banco de dados ou planilhas com dados pessoais.
- Confirme informações antes de abordar uma empresa.
- A IA deve distinguir fatos, hipóteses e informações ausentes.
- Avaliações do Google indicam reputação percebida; não comprovam posição em resultados de busca.
- A ABMSOL não deve prometer primeiro lugar no Google, rankings, vendas, prazos fixos ou resultados garantidos.
- A oferta de Instagram básico limita-se à padronização do perfil, bio, links e destaques; não representa gestão contínua de conteúdo.

## Solução de problemas

### O painel não inicia

- Confira a mensagem exibida no terminal.
- Execute novamente `ABRIR_PAINEL.bat`.
- Verifique se outro processo do projeto está utilizando a pasta ou o ambiente virtual.

### Erro de dependência ou pip no Windows

- Feche outras janelas que estejam usando o mesmo ambiente.
- Execute novamente o iniciador.
- Se o ambiente virtual estiver corrompido, faça backup dos dados locais antes de recriá-lo.

### Gemini retorna HTTP 429

A API sinalizou limite de requisições ou cota. Diminua o ritmo, aguarde a janela de recuperação e verifique os limites do projeto Google AI Studio/Google Cloud.

### Gemini retorna HTTP 503 ou 500

O serviço pode estar temporariamente indisponível. O processador agenda retentativas automáticas para esses códigos. Se as tentativas se esgotarem, utilize a retentativa individual ou em grupo depois de verificar o estado do serviço.

### Uma empresa aparece como falha

Abra os detalhes do erro na central Gemini. Erros de chave, configuração, resposta inválida ou dados incompatíveis podem exigir correção antes de retentar.

### O progresso não se atualiza

Use **Atualizar andamento** na tela Gemini. O progresso é lido do banco SQLite; o estado do processador e as tarefas ficam persistidos ali.

## Histórico de versões

Consulte [CHANGELOG.md](CHANGELOG.md) para o histórico consolidado de funcionalidades, correções e mudanças de operação.


### Pausa global por esgotamento de cota (v2.2)
- O processador interpreta `Retry-After`, detalhes `retryDelay` da API e mensagens como `Please retry in 3h...`.
- Quando identifica HTTP 429 por cota esgotada com prazo informado, não marca a empresa como falha definitiva nem continua chamando o Gemini para os demais leads.
- A tarefa que recebeu o 429 fica aguardando até o horário de recuperação; as demais permanecem na fila.
- O processador mostra o estado `quota_wait` e o horário previsto de retomada na interface.
- Ao atingir o horário, a fila continua automaticamente, desde que o painel e o computador permaneçam ligados. Se o processo for fechado, basta reabrir o painel e retomar; o horário de espera está salvo no SQLite.


### Enriquecimento automático por Google + BrasilAPI + Maps

No detalhe de cada lead, a ação **Pesquisar CNPJ e atualizar dados no Google** pesquisa o nome da empresa e a cidade no Google, extrai CNPJs encontrados nos trechos públicos e apresenta os candidatos para confirmação. Após a confirmação, consulta a BrasilAPI para obter os dados cadastrais e o QSA e aplica os dados do Google Maps selecionado.

O telefone comercial confirmado no Google Maps é atualizado mesmo quando já existe um telefone no CRM, permitindo corrigir números antigos. Site, endereço e demais campos factuais só preenchem campos vazios; informações existentes não são substituídas automaticamente. Resultados não encontrados permanecem como pendências para pesquisa manual.

A extração pesquisa com variações do nome e da cidade e também abre páginas encontradas pelo Google, pois muitos diretórios exibem o CNPJ apenas dentro da página, não no resumo da busca. Ainda pode haver sites que bloqueiem a leitura automatizada ou não publiquem o CNPJ. A confirmação humana é obrigatória; o sistema não presume que um CNPJ encontrado pertence à empresa sem validação.


### Pesquisa sem Search Grounding pago

O enriquecimento coleta páginas e trechos públicos do Google por Playwright e envia o conteúdo coletado ao Gemini API sem habilitar Google Search Grounding. Isso evita a cota separada de Search Grounding, mas não elimina os limites gratuitos de chamadas/tokens da própria Gemini API. A coleta depende do acesso público às páginas e pode falhar diante de bloqueios, CAPTCHA ou mudanças no mecanismo de busca. O Gemini interpreta apenas as evidências coletadas; não deve inventar CNPJ ou contatos. As URLs de origem são mantidas para conferência.


### Organização da ficha do CRM para prospecção

Dentro da aba CRM, cada lead é organizado em quatro abas: **Prospecção** (resumo de oportunidade, decisores e canais), **Cadastro** (dados editáveis e acompanhamento), **Enriquecimento** (CNPJ, Maps, QSA, contatos públicos e histórico) e **Auditoria** (avaliação do site ou presença cadastrada). O filtro **Oportunidade digital** permite separar empresas sem site cadastrado das que possuem site.

A ficha de prospecção prioriza a identificação do decisor e de canais profissionais. Telefone comercial não é tratado automaticamente como telefone direto do decisor nem como WhatsApp. A ausência de site no CRM é um sinal para verificar, não prova de que a empresa não tenha site.

As auditorias passaram a priorizar a oferta de criação/melhoria de sites e, quando houver evidência, presença no Google e nas IAs. Outros serviços só devem ser sugeridos quando os dados apresentarem uma necessidade específica.


### Assistente comercial e Academia de Prospecção

A aba CRM inclui um roteiro guiado por etapa da conversa e um copiloto Gemini sem Search Grounding. O usuário pode colar a resposta recebida do lead; o Gemini interpreta o contexto, sugere uma resposta respeitosa, identifica possível objeção, propõe uma pergunta opcional de aprendizado e recomenda o próximo passo. O usuário revisa e envia manualmente.

As interações ficam em tabela própria no SQLite, separadas das observações gerais do lead. São registrados etapa, canal, mensagem, resposta, resultado, objeção, aprendizado e próxima ação. Pedido explícito para não receber contato marca o lead como **Não contatar**. Retornos futuros só devem ser registrados quando combinados com o potencial cliente.

A Academia de prospecção reúne o método comercial consultivo de sete etapas e exemplos de respostas a objeções recuperados da planilha ABMSOL_CRM_Prospeccao_Consolidado_lote6_metodo_comercial.xlsx. Também apresenta métricas agregadas de interações e motivos de objeção para aprendizado. O copiloto usa a chave Gemini já configurada e continua sujeito às cotas da API; não realiza envio automático de mensagens.


### QSA e Empresário Individual

O CRM diferencia sociedade com QSA, Empresário Individual e consulta sem QSA retornado. Para Empresário Individual, usa a razão social como identificação inicial do titular e permite pesquisar contatos profissionais públicos desse titular com Gemini. Para outras naturezas sem QSA, informa que a fonte não retornou integrantes e não conclui que a empresa não tenha responsáveis. A identificação automática do titular é uma referência cadastral inicial; confirme a identidade antes de abordar.


## Validação de contatos — 2.10.3

O CRM não presume que a razão social seja o nome civil do titular. Contatos profissionais só são exibidos quando a mesma fonte comprova o número de telefone, a empresa e a cidade do lead. Resultados antigos sem essa validação são ocultados até nova pesquisa.
