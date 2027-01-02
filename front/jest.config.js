// O fuso de quem usa o app: no CI a máquina está em UTC, e as telas mostram o dia do aparelho.
process.env.TZ = 'America/Sao_Paulo';

module.exports = {
  preset: 'jest-expo',
  setupFiles: ['fake-indexeddb/auto'],
  setupFilesAfterEnv: ['./numero-cru.jest.ts'], // nenhuma tela mostra número sem o formato do Brasil
  // Com a suíte do back-end rodando junto, telas passam dos 5 s padrão e falham sem erro (revisão final da #51).
  testTimeout: 30000,
  testPathIgnorePatterns: ['/node_modules/', '/e2e/'], // os do navegador rodam no Playwright (npm run e2e)
};
