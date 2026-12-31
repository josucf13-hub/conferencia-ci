// O maplibre-gl já vem pronto e cria o worker com o texto das próprias funções. Passando pelo Babel, elas chamam
// auxiliares que o worker não tem ("m is not defined") e o mapa do app instalado não desenha (#94b).
const doExpo = require.resolve('babel-preset-expo', { paths: [require.resolve('expo/package.json')] });
module.exports = {
  overrides: [{ exclude: (arquivo) => /node_modules\/maplibre-gl\//.test(arquivo ?? ''), presets: [doExpo] }],
};
