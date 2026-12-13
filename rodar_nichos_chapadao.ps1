param(
    [int]$Bloco = 0  # 0 = roda todos | 1 a 7 = roda apenas o bloco escolhido
)

.\.venv\Scripts\Activate.ps1

$cidade = "Chapadão do Sul, MS"
$maxLeads = 30

$blocos = @{
    # BLOCO 1: Urgência e Serviços Rápidos (Foco: Landing Page de alta conversão)
    1 = @(
        "desentupidora",
        "dedetizadora",
        "guincho 24 horas",
        "marido de aluguel",
        "climatizacao e ar condicionado",
        "assistencia tecnica eletrodomesticos",
        "assistencia tecnica celular",
        "fretes e mudancas"
    )

    # BLOCO 2: Casa, Construção e Alto Ticket (Foco: Site Completo + Portfólio)
    2 = @(
        "energia solar",
        "esquadrias de aluminio",
        "marcenaria sob medida",
        "vidracaria",
        "arquitetura e interiores",
        "paisagismo e jardinagem",
        "piscinas e manutencao",
        "automacao residencial"
    )

    # BLOCO 3: Saúde Terapêutica e Reabilitação (Foco: Landing Page / Agendamento)
    3 = @(
        "fonoaudiologo",
        "terapeuta ocupacional",
        "podologo",
        "nutricionista esportivo",
        "studio de pilates",
        "clinica de fisioterapia",
        "psicologo",
        "psicopedagogo"
    )

    # BLOCO 4: Odontologia de Alto Valor (Foco: Landing Page por tratamento)
    4 = @(
        "clinica odontologica",
        "implantodontista",
        "ortodontista",
        "endodontista",
        "periodontista",
        "protese dentaria"
    )

    # BLOCO 5: Especialidades Médicas (Foco: Site Institucional / Autoridade)
    5 = @(
        "pediatra",
        "ortopedista",
        "neurologista",
        "cardiologista",
        "ginecologista",
        "endocrinologista",
        "nefrologista",
        "psiquiatra"
    )

    # BLOCO 6: Negócios Locais, Pet e Educação (Foco: Site Completo + Google Meu Negócio)
    6 = @(
        "corretora de seguros",
        "escritorio de contabilidade",
        "clinica veterinaria",
        "banho e tosa",
        "buffet infantil",
        "escola de danca",
        "escola de musica",
        "auto escola",
        "agronomo",
        "criacao de animais",
        "empresa de transporte de animais",
        "gado leiteiro",
        "empresa de transporte de gado",
        "insumos agricolas",
        "inseminacao artificial"
    )

    # BLOCO 7: Estética e Beleza (Deixar por último - mais dependentes de Instagram)
    7 = @(
        "harmonizacao facial",
        "clinica de estetica",
        "massoterapia",
        "spa",
        "clinica de depilacao",
        "studio de maquiagem",
        "barbearia",
        "salao de beleza"
    )

    # BLOCO 8: Inseminação bovina, cuidado bovino, algodão, trigo, girassóis
    8 = @(
        "inseminacao bovina",
        "cuidado bovino",
        "algodao",
        "trigo",
        "girassois"
    )

    # BLOCO 9: Alimentos, bebidas, tabaco, farmacia, drogaria, perfumaria, cosméticos, limpeza, etc.
    9 = @(
        "alimentos",
        "bebidas",
        "tabaco",
        "farmacia",
        "drogaria",
        "perfumaria"
    )
}

# Define quais nichos vão rodar
$nichosParaRodar = @()
if ($Bloco -gt 0 -and $blocos.ContainsKey($Bloco)) {
    $nichosParaRodar = $blocos[$Bloco]
    Write-Host "Modo Bloco $Bloco selecionado ($($nichosParaRodar.Count) nichos)." -ForegroundColor Cyan
} else {
    foreach ($chave in ($blocos.Keys | Sort-Object)) {
        $nichosParaRodar += $blocos[$chave]
    }
    Write-Host "Modo Completo selecionado ($($nichosParaRodar.Count) nichos)." -ForegroundColor Cyan
}

foreach ($nicho in $nichosParaRodar) {
    Write-Host "`n==========================================" -ForegroundColor Yellow
    Write-Host "Buscando: $nicho em $cidade" -ForegroundColor Green
    Write-Host "==========================================" -ForegroundColor Yellow

    python main.py buscar -c "$cidade" -k "$nicho" --max $maxLeads

    Write-Host "Pausa de 12 segundos para evitar bloqueio..." -ForegroundColor DarkGray
    Start-Sleep -Seconds 12
}

Write-Host "`nExtracao finalizada!" -ForegroundColor Cyan
