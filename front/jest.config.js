// O fuso de quem usa o app: no CI a máquina está em UTC, e as telas mostram o dia do aparelho.
process.env.TZ = 'America/Sao_Paulo';

const comum = {
  preset: 'jest-expo',
};
module.exports = {
  // Com a suíte do back-end rodando junto, telas passam dos 5 s padrão e falham sem erro (revisão final da #51).
  // Só vale aqui em cima: dentro de um projeto o Jest ignora e volta aos 5 s.
  testTimeout: 30000,
  projects: [
    {
      ...comum,
      displayName: 'web',
      setupFiles: ['fake-indexeddb/auto'],
      setupFilesAfterEnv: ['./numero-cru.jest.ts'], // nenhuma tela mostra número sem o formato do Brasil
      testPathIgnorePatterns: ['/node_modules/', '/e2e/', '/__tests__/nativo/'], // os do navegador rodam no Playwright (npm run e2e)
      // O preset é o do iPhone e pegaria o .native de cada peça; aqui valem as da web. O QR fica de fora: o
      // desenho dele pede o document do navegador, e quem confere é o Playwright.
      moduleNameMapper: {
        '^(\\.{1,2}/(?:.*/)?(?:servidor|aparelho|rascunho-guardado|guardadas|compartilhar|arquivo|leitor|leitor-danfe|rede|entrar-no-app|onde-estou|icone|identidade|imagem|localizacao|notificacao))$': ['$1.ts', '$1.tsx'],
      },
    },
    {
      ...comum,
      displayName: 'app instalado',
      testMatch: ['**/__tests__/nativo/*.test.ts?(x)'],
      setupFilesAfterEnv: ['./__tests__/nativo/celular.ts', './numero-cru.jest.ts'],
      // A curva P-256 (@noble) vem em módulo ES, que o Jest precisa transformar.
      transformIgnorePatterns: ['/node_modules/(?!(react-native|@react-native|expo|@expo|@noble|standard-navigation))'],
    },
  ],
};
