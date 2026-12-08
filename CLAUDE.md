# Relatório de consumo das colhedoras (CRV)

Ao gerar ou atualizar o relatório, use sempre o gerador. Não redesenhe a página à mão.

```
python3 gerar/gerar_relatorio.py --pdf <INDICADOR.pdf> --monit <MONIT1.csv> [<MONIT2.csv> ...] --frentes 1,2,3,5,6
```

## Entradas
- PDF "INDICADOR CONSUMO DE COMBUSTÍVEL — COLHEDORAS". Quando o PDF traz várias semanas lado a lado (SEMANA, SEMANA 2, SAFRA...), o gerador usa a última coluna, a semana mais recente; `--coluna N` escolhe outra (1 = primeira) (03/11/2026). Essa coluna define o período e traz horas, diesel, L/h, toneladas e L/t por frota e por frente.
- CSVs do monit (separados por `;`) da mesma semana.
- Comparação com a semana anterior (03/11/2026): usa a coluna do PDF antes da usada. Aparece nos cartões do topo ("ant." + variação), na coluna "vs" da tabela (diferença de L/h; verde caiu, vermelho subiu) e nos gráficos de L/h e L/t por frente (barra cinza = semana anterior). `--monit-anterior <CSV>` acrescenta motor ocioso e tempo acima de 2.000 RPM (geral e por frente). O monit da semana anterior pode ser tirado da base histórica (`base-colhedoras/dados/monit.csv.gz`, separado por vírgula: converter para `;`).
- Semanas (04/11/2026): cada execução salva a semana em `semana-AAAA-MM-DD_AAAA-MM-DD.html`, refaz `semanas.js` (lista do seletor "Semana" no topo) e copia a semana mais recente para `index.html`. Para incluir uma semana antiga, rode o gerador com `--coluna N` (e o monit dela); a página inicial continua na mais recente. Faça commit das páginas `semana-*.html` e do `semanas.js` junto com o `index.html`.
- Horas corrigidas (10/11/2026): `--horas FROTA=H [FROTA=H ...]` troca as horas de frotas com horímetro errado no PDF e refaz o L/h da frota e o total da frente; a correção vai para as notas da página. Na semana 02–08/11/2026: 62513=60,3 e 62523=102,5.
- PDF com colunas SEMANA / MÊS / SAFRA: a última é a safra, então use `--coluna 1` para pegar a semana (10/11/2026).
- Sem coluna da semana anterior no PDF (ex.: `--coluna 1`), a comparação vem da página `semana-*.html` já gerada que termina na véspera (consumo, motor ocioso e RPM) (16/11/2026).
- Semana 09–15/11/2026: o indicador de 16/11 trazia 62503 com 361,3 h; o de 17/11 06:57 já veio certo (75,9 h) e é o usado, sem `--horas`.
- Monit (08/12/2026): só entram as leituras com "Tipo de Equipamento" = COLHEDORA. A exportação de 30/11–06/12/2026 veio com transbordos das frentes (62250, 62254, 62256), que ficam de fora.
- Frentes padrão: 1, 2, 3, 5 e 6 (frentes 5 e 6 incluídas a pedido do usuário em 28/10/2026).

## Padrão aprovado pelo usuário (28/10/2026)
- **Layout** em `gerar/modelo.html`:
  - Colunas (reorganizadas em 30/10/2026):
    - Esquerda: tabela por colhedora com total por frente; motivo e turno do motor ocioso.
    - Meio: registros de motor ocioso (% ocioso por colhedora com meta de 10%, horas ociosas top 10, paradas longas >10 e >30 min, ocioso diário); motor ocioso por operador; L/h e L/t por frente (embaixo).
    - Direita: faixa de RPM geral e por frente com top 10 colhedoras em excesso de RPM (>2.000); top 10 operadores em excesso de RPM; quadro sem Solinftec. (O quadro "Top 5 operadores em horas trabalhadas x % acima de 2.000 RPM" foi retirado a pedido do usuário em 04/11/2026.)
  - Rankings de % ocioso, horas ociosas e excesso de RPM por colhedora são clicáveis: abrem os operadores daquela colhedora (motor ligado, ocioso, % ocioso, tempo e % acima de 2.000 RPM). Na lista de operadores, o % ocioso é clicável: abre os apontamentos (motivos) do motor ocioso daquele operador naquela colhedora, com horas, % do ocioso e % do motor ligado, e botão para voltar (30/10/2026).
  - Nos rankings por operador, ao lado do nome: frente e colhedora com mais horas (+N = outras colhedoras). **Todo nome de operador é clicável** (azul sublinhado: rankings de motor ocioso e de excesso de RPM, quadro "Operadores acima de 2.000 RPM por frente", janela da colhedora e janela da frente) e abre as colhedoras que ele operou, sempre com os dois índices: motor ligado, % do tempo, ocioso (h e %) e acima de 2.000 RPM (h e %), por colhedora e no total; a coluna "% do tempo do operador" só aparece para quem operou mais de uma colhedora. Aberta de dentro de outra janela, tem botão para voltar (03/11/2026).
  - Faixa de RPM por frente: cada frente é clicável e abre os operadores daquela frente (pelo menos 1 h de motor ligado), do que mais passou de 2.000 RPM para o que menos passou, com colhedora, horas, % acima de 2.000 (vermelho acima da média da frente) e a barra das faixas de RPM (30/10/2026). Abaixo do gráfico, quadro "Operadores acima de 2.000 RPM por frente" com os 3 operadores de cada frente com maior % acima de 2.000 (sem contar "Sem Operador").
  - Motor ocioso por motivo: 7 maiores motivos + "Outros". "Outros" é clicável e abre cada motivo com horas, % de Outros e % do total ocioso (30/10/2026).
  - Top 10 colhedoras em excesso de RPM: ao lado do número da colhedora, a frente (ex.: 22525 · F6) (17/11/2026).
  - Quadro "Com abastecimento, sem dados no Solinftec" (frotas do PDF sem monit), no fim da coluna direita.
  - Botão "Baixar PDF" no topo, ao lado do período (04/11/2026): abre a impressão do navegador ("Salvar como PDF"). A impressão (`@media print` no início do `modelo.html`) põe o painel inteiro numa folha A3 em pé, com o layout de 3 colunas e as cores da tela; o nome sugerido do arquivo é "Consumo colhedoras <período>".
- **Cores de RPM**:
  - Verde: marcha lenta (até 900).
  - Azul claro: 901–1.500.
  - Azul escuro: 1.501–1.800.
  - Amarelo pastel: 1.801–1.900.
  - Laranja: 1.901–2.000.
  - Vermelho: 2.001+ (excesso).
- **Faixas de RPM** (30/10/2026): 1–900, 901–1.500, 1.501–1.800, 1.801–1.900, 1.901–2.000 e 2.001+, no gráfico geral e por frente.
- **Metas**: 34,00 L/h (alterada de 32,00 a pedido do usuário em 03/11/2026; o valor fica só em `META_LH` no gerador) e 10% de motor ocioso.
- **Horas** sempre exibidas em horas:minutos (0:30 = 30 min; 57:30), nunca no decimal do Solinftec; os cálculos (L/h, %) usam as horas decimais (30/10/2026).
- **Motor ocioso**:
  - É a sequência de leituras em PARADA com motor ligado (Sim ou RPM ≥ 700).
  - Cada leitura vale até a próxima, com limite de 10 min.
  - Descontam-se 90 s de cada parada.
- **Operador** vazio ou "null" no monit conta como "Sem Operador" (30/10/2026).
- **Rankings de operador e de RPM**: só entram com pelo menos 5 h de motor ligado.
- **Assinatura no rodapé**: "Desenvolvido por João Vitor - CRV".

## Mudanças
- Mudanças de visual vão em `gerar/modelo.html`; os dados entram em `__DADOS__`.
- Mudanças de cálculo vão em `gerar/gerar_relatorio.py`.
- Depois de mudar qualquer um dos dois, regenere o `index.html`, confira a página no navegador e faça commit e push.
- Central COA (04/12/2026): o relatório também aparece na Central COA, menu Consumo. Depois de gerar e fazer push aqui, rode `python3 consumo/sincronizar.py colhedoras` dentro de `centralcoa-crvmg.github.io` (repositório centralcoa-crvmg/centralcoa-crvmg.github.io) e faça commit e push lá (pasta `consumo/colhedoras/`).
