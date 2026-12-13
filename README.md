# Captura de Leads ABMSOL

Painel local para pesquisar empresas no Google Maps/Places e exportar os resultados. O projeto também mantém os comandos de terminal e os scripts PowerShell já existentes.

## Começar pelo painel (Windows)

1. Extraia a pasta do ZIP para um local permanente no computador.
2. Dê dois cliques em **`ABRIR_PAINEL.bat`**.
3. Na primeira execução, o programa cria o ambiente Python, instala as dependências e o Chromium do Playwright.
4. O navegador abrirá o painel local. Escolha a cidade, os segmentos e clique em **Iniciar captura**.

Na primeira execução, mantenha a janela preta aberta enquanto usa o painel. Para encerrar, feche a janela do terminal.

Se o Windows bloquear a execução do script, clique com o botão direito em `ABRIR_PAINEL.bat` e escolha abrir. O iniciador usa PowerShell com política de execução restrita apenas para esse processo.

## O que o painel oferece

- Busca em vários segmentos em uma única execução.
- Pesquisa por Google Maps (Playwright) ou Places API (se houver chave configurada).
- Inclusão de negócios com e sem site identificado.
- Tabela de conferência e indicadores da captura.
- Exportação automática em CSV, XLSX e JSON para `output/`.
- Arquivos organizados por cidade.

**Importante:** site vazio ou não identificado não prova que a empresa não tenha site. A ferramenta registra o que a fonte encontrou; a validação comercial deve ser feita antes da abordagem.

## Configuração opcional da Places API

O modo Google Maps funciona sem chave, usando Playwright. Para usar a Places API:

1. Ative Places API (New) no Google Cloud.
2. Configure `GOOGLE_PLACES_API_KEY` no arquivo `.env`.
3. Não compartilhe nem envie seu `.env`; ele contém credenciais locais.

## Uso pelo terminal (alternativa)



```powershell
# Rio Preto, grupo saúde, só quem não tem site
python main.py buscar -c "São José do Rio Preto, SP" -g saude --max 30

# Cidade menor promissora
python main.py buscar -c "Mirassol, SP" -g padrao --max 25

# Categorias manuais
python main.py buscar -c "José Bonifácio, SP" -k "dentista,salão de beleza,oficina mecânica"

# Ver browser (debug)
python main.py buscar -c "Bady Bassitt, SP" -g beleza --no-headless

# Places API oficial
python main.py buscar -c "São José do Rio Preto, SP" -m api -g servicos

# Listar grupos de categorias
python main.py grupos
```

## Categorias

Edite `data/categorias.json` para montar packs (saúde, beleza, serviços, etc.).

## Places API (opcional)

1. Google Cloud Console → ative **Places API (New)**
2. Crie uma API key
3. Coloque em `.env` como `GOOGLE_PLACES_API_KEY=`

## Dicas de prospecção

- Comece com cidades menores (menos concorrência de agências).
- Foque nichos que vendem bem site + WhatsApp: clínicas, estética, advogados, oficinas.
- Use `--max 20` primeiro para validar a cidade antes de varrer tudo.
- Respeite a LGPD: use os dados para contato comercial legítimo e ofereça opt-out.

## Observações

- O layout do Google Maps muda; se o scraper falhar, rode com `--no-headless` para ver o que acontece, ou use `--modo api`.
- Não abuse de volume/velocidade no scraper (use `--delay`).


## Solução de problemas no Windows

- Se aparecer erro `WinError 32` relacionado ao pip, feche outras janelas/terminais que estejam usando este projeto e execute `ABRIR_PAINEL.bat` novamente.
- O iniciador verifica se o ambiente virtual está íntegro e recria `.venv` quando o pip está quebrado. Isso não apaga os arquivos da pasta `output/`.
- O iniciador não atualiza o pip automaticamente, reduzindo conflitos de arquivos bloqueados no Windows.


## CRM integrado e inteligência Gemini

A versão atual inclui CRM local em SQLite, importação inicial do arquivo `data/crm_inicial_abmsol.xlsx`,
captura sincronizada diretamente com o CRM, acompanhamento comercial, exportação e análise assistida pelo Gemini.

### Ativar o Gemini
1. Abra https://aistudio.google.com/apikey e crie uma chave.
2. Abra o arquivo `.env` na pasta do projeto.
3. Preencha `GEMINI_API_KEY=sua-chave`.
4. Salve e reinicie o painel.
5. Na aba **Inteligência Gemini**, escolha o escopo e analise em pequenos lotes para controlar o consumo.

A análise usa apenas os dados cadastrados. Ela não comprova, por si só, qualidade real do site nem posição no Google.
A pontuação é uma estimativa preliminar de potencial comercial, não uma métrica oficial de SEO.
O banco de dados fica em `data/abmsol_crm.sqlite3`. Faça backups pela aba **Exportar / backup**.
A importação do CRM consolidado ocorre automaticamente somente quando o banco ainda está vazio; os arquivos originais e a pasta `output/` são preservados.


## Gemini contínuo v2
1. Faça backup de `data/abmsol_crm.sqlite3` e do `.env` antes de atualizar.
2. Atualize os arquivos do programa, mas mantenha o banco `data/abmsol_crm.sqlite3` e o `.env`.
3. A nova versão cria as tabelas de fila e histórico automaticamente.
4. Na aba Inteligência Gemini, clique em **Preparar fila completa** e depois em **Retomar / iniciar análise contínua**.
5. A fila prioriza os leads que já tinham análise (131 no banco enviado) e depois os ainda não analisados (1.197).
6. O progresso fica salvo no SQLite. Se o painel fechar, reabra e clique em **Retomar / iniciar análise contínua**.
7. HTTP 408/429/500/502/503/504 recebe até três retentativas adicionais (espera crescente); falhas finais podem ser reencaminhadas pelo botão correspondente.
8. Configuração conservadora: 5 sucessos por lote, 8 segundos entre chamadas e 90 segundos entre lotes. A cota do Google continua valendo.


### Retentativas manuais na fila
- Cada empresa em falha esgotada tem botão **Retentar** na própria linha.
- É possível selecionar várias e usar **Retentar selecionadas**.
- **Retentar todas as falhas** exige confirmação.
- As ações reabrem a tarefa existente; não criam duplicatas. O registro anterior do erro permanece até a nova tentativa.
