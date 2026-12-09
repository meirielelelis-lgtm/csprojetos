# Painel de Proposições · Célio Studart

Página online que mostra os projetos do deputado (projetos de lei, PECs, requerimentos, indicações, emendas e demais tipos, de autoria e coautoria) com a situação atual, a última movimentação e o histórico recente de cada um. Os dados vêm das APIs de Dados Abertos da Câmara dos Deputados e do Senado Federal e são conferidos sozinhos de hora em hora.

## Como funciona

- `docs/index.html` é a página.
- `docs/dados.json` é o arquivo com os dados (criado e atualizado pelo robô).
- `docs/temas.json` define os temas do mandato (vocês podem editar).
- `scripts/atualizar.py` é o robô que consulta a Câmara.
- `.github/workflows/atualizar.yml` é o agendamento: roda o robô de hora em hora e publica a página.

Tudo roda de graça no GitHub. Não precisa de servidor nem de instalar nada no computador.

## Publicar (uma vez só, uns 10 minutos)

1. Crie uma conta gratuita em https://github.com (se ainda não tiver).
2. Clique em **New repository** (botão verde). Dê um nome, por exemplo `painel-celio`, marque **Public** e clique em **Create repository**.
3. Na página do repositório, clique em **uploading an existing file**. Arraste a pasta `docs` e a pasta `scripts` (as duas de uma vez) e clique em **Commit changes**.
4. Crie o arquivo do agendamento (no Mac e no Windows a pasta `.github` costuma ficar oculta, por isso é melhor criar pelo site):
   - clique em **Add file > Create new file**;
   - no nome, digite exatamente `.github/workflows/atualizar.yml`;
   - cole o conteúdo do arquivo `atualizar.yml` que está nesta pasta e clique em **Commit changes**.
5. Vá em **Settings > Pages**. Em **Source**, escolha **GitHub Actions**.
6. Vá na aba **Actions**, clique em **Atualizar painel** (à esquerda), depois em **Run workflow > Run workflow**. A primeira vez demora uns 5 a 15 minutos, porque busca todas as proposições.
7. Quando aparecer o sinal verde, o endereço da página fica em **Settings > Pages** (algo como `https://seu-usuario.github.io/painel-celio/`). É esse link que você abre e compartilha.

A partir daí não precisa fazer mais nada: o robô confere tudo de hora em hora e, uma vez por semana, faz uma revisão completa de autores e histórico.

## Ajustes simples

Todos ficam no arquivo `.github/workflows/atualizar.yml`, na parte `env:`:

- **Outro deputado:** troque `DEPUTADO_ID` (o número que aparece no endereço do perfil na Câmara, por exemplo `camara.leg.br/deputados/204488`).
- **Tipos de proposição:** `TIPOS` vazio traz todos os tipos. Para limitar, use por exemplo `PL,PLP,PEC,PDL`.
- **Frequência:** a linha `cron: "23 * * * *"` significa de hora em hora. Para a cada 3 horas, use `"23 */3 * * *"`.

Para forçar uma atualização na hora: aba **Actions > Atualizar painel > Run workflow** (marque "Revisão completa" se quiser reconsultar autores e histórico de tudo).

## Temas

Cada proposição aparece com dois tipos de tema:

- **Temas do mandato** (etiquetas verdes): definidos no arquivo `docs/temas.json`. Cada tema tem uma lista de palavras; se a ementa ou as palavras-chave da proposição tiverem alguma delas, ela entra no tema. Palavra terminada em `*` pega o começo da palavra (por exemplo, `autis*` pega autismo e autista).
- **Temas oficiais da Câmara** (etiquetas cinzas): a classificação que a própria Câmara faz. Emendas e pareceres usam os temas do projeto principal.

Para mudar os temas do mandato: no GitHub, abra `docs/temas.json`, clique no lápis (Edit), altere e clique em **Commit changes**. A página se atualiza em poucos minutos, sem precisar esperar o robô. Para colocar um tema na mão numa proposição específica, use a parte `ajustes`, por exemplo `"PL 2475/2025": ["Causa animal"]`.

## Em pauta

A área **Em pauta** mostra, em duas abas (**Em comissão** e **No Plenário**), as proposições do deputado que estão na pauta das reuniões deliberativas das comissões e das sessões do Plenário nas próximas 3 semanas, pela agenda oficial da Câmara. Para cada uma aparecem o dia e a hora, a comissão, o relator, o parecer, o regime e, depois da reunião, o resultado (por exemplo, "Aprovado o Parecer"). Emendas e projetos apensados aparecem quando o projeto principal está na pauta. As pautas são conferidas a cada rodada do robô; em dia de votação, vale disparar uma atualização manual.

## Senado

A área **No Senado** lista os projetos que já saíram da Câmara, com a situação no Senado, onde estão, a última movimentação e o histórico completo. Os dados vêm da API do Senado e são conferidos a cada rodada do robô. Projetos antigos (anteriores a 2019) ganham outro número no Senado (por exemplo, o PL 466/2015 virou PL 2550/2026). O robô encontra esse número novo sozinho, pelo registro de origem que o Senado guarda, e mostra os dois na página.

## Observações

- Se o repositório ficar 60 dias sem nenhuma alteração, o GitHub pausa o agendamento e manda um e-mail; basta clicar em reativar. Na prática isso não deve acontecer, porque cada movimentação nova gera uma alteração.
- A categoria de cada projeto (em tramitação, aprovada na Câmara, virou lei, arquivada/encerrada) é calculada a partir da situação informada pela Câmara.
