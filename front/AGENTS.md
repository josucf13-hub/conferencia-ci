Este é um app Expo/React Native. Priorize padrões pensados primeiro para o celular, desempenho e compatibilidade entre plataformas.

Tradução para o português do texto que o `@expo/agent-cli` gerou em inglês. Rodar `npx @expo/agent-cli agents:setup` de novo reescreve em inglês o trecho entre os marcadores `EXPO AGENT CLI MANAGED BLOCK`; traduza de novo se rodar.

## O Expo mudou: não confie no que você aprendeu no treino

O Expo traz mudanças incompatíveis a cada versão do SDK. As APIs de que você se lembra provavelmente foram renomeadas, movidas ou removidas. Antes de escrever código que use o SDK do Expo, os Expo Services ou uma API do React Native:

1. Rode `npx @expo/agent-cli docs:search <consulta>`.
2. Se o CLI não achar a documentação deste SDK, use a versão principal do `expo` no `package.json` para buscar `https://docs.expo.dev/versions/v<principal>.0.0/`.
3. Para o resto, busque https://docs.expo.dev/llms.txt: um índice de toda a documentação do Expo, com correções de enganos comuns dos modelos. Siga os links até a página de que precisa; nunca responda de memória.

## Navegação e rotas

- Use o **Expo Router** para toda a navegação. As rotas ficam em `src/app/`: cada arquivo ali é uma tela, e os arquivos `_layout.tsx` definem os navegadores. Código que não é rota (componentes, hooks, utilitários) fica fora de `src/app/`.
- Importe `Link`, `router` e `useLocalSearchParams` de `expo-router`.
- Documentação: https://docs.expo.dev/router/introduction.md

## Expo Services

- Use o Expo Build (`eas build`, antes EAS Build) para construir e assinar o app na nuvem, sem Xcode nem Android Studio na máquina.
- Use o Expo Submit (`eas submit`, antes EAS Submit) para mandar as builds às lojas.
- Use o Expo Update (`eas update`, antes EAS Update) para publicar atualizações pela rede.

Rode o EAS CLI como `bunx eas-cli <comando>` em projetos com Bun, ou `npx eas-cli@latest <comando>` nos outros. Use essa forma onde a documentação mostra `eas <comando>`.
Documentação: https://docs.expo.dev/eas/index.md

## Regras

- Se as pastas `ios/` e `android/` não existem, elas são geradas (Continuous Native Generation). Nunca as crie nem edite à mão: configure o comportamento nativo no `app.json` e em config plugins.
- O Expo Go só traz os módulos nativos que vêm com ele. Depois de acrescentar uma biblioteca, rode `npx @expo/agent-cli status` para saber se o app ainda roda no Expo Go ou precisa de uma development build.
- Instale pacotes com `npx @expo/agent-cli install <pacote>`, nunca com npm, yarn, pnpm ou bun add. Ele escolhe as versões compatíveis com o SDK.
- Antes de dar uma tarefa por terminada, rode `npx @expo/agent-cli typecheck` e `npx @expo/agent-cli lint`.
- Prefira os módulos do Expo recomendados a bibliotecas de terceiros, e confira as skills disponíveis antes de acrescentar dependências.

<!-- BEGIN EXPO AGENT CLI MANAGED BLOCK -->
<!-- Gerado por `npx @expo/agent-cli agents:setup` e traduzido à mão. Tudo entre os marcadores é reescrito na próxima vez que ele rodar. -->

## Comandos

Para as operações abaixo, use o `@expo/agent-cli` no lugar dos comandos equivalentes de outras partes deste arquivo ou das skills carregadas. Use `bunx` em vez de `npx` quando houver `bun.lock`.

- `npx @expo/agent-cli status`: a versão do SDK, as pastas nativas, se o Expo Go roda o app e os próximos passos sugeridos.
- `npx @expo/agent-cli install <pacote>`: instala o pacote na versão que este SDK pede e diz o que muda no nativo. `install --fix` conserta versões incompatíveis.
- `npx @expo/agent-cli dev --ios` (ou `--android` ou `--web`): põe o app num aparelho: mostra o plano, executa e só constrói quando o projeto precisa de build. Com `--plan`, mostra os passos sem executar.
- Se o Metro estiver rodando quando você acrescentar um arquivo de uma plataforma (como `*.web.ts`) ou acrescentar, mudar ou remover configuração do Metro, rode `npx @expo/agent-cli dev:stop` e repita o comando de dev ou start antes de conferir o app.
- `npx @expo/agent-cli smoke --ios` (ou `--android`): a conferência antes de terminar: o servidor de dev empacota, o app sobe e nada lança erro. Também salva uma captura da tela do app e mostra o caminho; abra para conferir o que a tela mostra.

Para o resto, rode `npx @expo/agent-cli help workflow`: os outros comandos em ordem, os códigos de saída e o contrato do `--json`. `npx @expo/agent-cli help <comando>` dá as opções e exemplos de um comando.

## Documentação do Expo

- `npx @expo/agent-cli docs:search <consulta>` detecta o SDK do projeto, baixa a documentação que falta e devolve os trechos mais relevantes com caminho do arquivo local e número da linha.
- `npx @expo/agent-cli docs:sync` baixa ou atualiza a documentação sem fazer busca.

Os dois comandos mostram a raiz da documentação e a pasta da referência da API do SDK escolhido. Ignore os outros SDKs em `versions/`. Prefira os arquivos locais a pedidos na web. Para `https://docs.expo.dev/<caminho>.md`, abra `<caminho>.md` na raiz da documentação.

## Aparelhos

Cada worktree ganha o seu aparelho: `dev` e `smoke` criam ou reaproveitam um simulador ou emulador ligado a esta worktree, e `navigate` e os comandos `runtime:*` usam esse aparelho. Agentes em worktrees paralelas não dividem um.
Rode `npx @expo/agent-cli dev --ios` (ou `--android`) antes de `navigate`, `runtime:reload` ou `runtime:stop`; sem isso eles recusam com `NO_BOUND_DEVICE` e dizem o comando. Nunca ligue, desligue nem apague você mesmo um simulador chamado `agent-cli …`, e nunca mate uma instância de emulador iniciada com `-read-only`: ela pode estar ligada a outra worktree.

## Skills do Expo

Para trabalho em apps Expo ou nos Expo Services, comece pela skill `expo-overview`. Se ela não estiver disponível, pergunte ao usuário se deve rodar `npx @expo/agent-cli agents:setup` para instalar as skills do Expo na conta dele. Depois leia as skills de pacote listadas abaixo que servirem.

<!-- BEGIN EXPO PACKAGE SKILLS -->

## Skills de pacote

Não há skills de pacote.

Rode `npx @expo/agent-cli skills:sync` depois de mudar dependências para atualizar este índice. Rode `npx @expo/agent-cli skills:list` para ver as skills de pacote disponíveis.

<!-- END EXPO PACKAGE SKILLS -->

Os comandos terminam com uma seção `Suggested next:`: comandos sugeridos para seguir, não passos obrigatórios. Rode um só quando servir ao seu objetivo do momento.

## Retorno ao Expo

Se uma ferramenta, skill ou documentação do Expo deixar você adivinhando, obrigar a contornar algo ou orientar errado, ofereça mandar um retorno com `npx @expo/agent-cli feedback`.

Nunca inclua segredos nem dados pessoais. Mostre a mensagem ao usuário e peça o consentimento dele antes de mandar. Se ele recusar, não pergunte de novo nesta sessão.

<!-- END EXPO AGENT CLI MANAGED BLOCK -->
