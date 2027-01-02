const { getDefaultConfig } = require('expo/metro-config');

const config = getDefaultConfig(__dirname);

// O app da Nota (#126) não leva a localização, e o código nativo sai no build (nota-sem-localizacao.js). Sem o módulo
// nativo, importar expo-location quebraria o app na abertura: o JavaScript recebe um módulo vazio.
if (process.env.EXPO_PUBLIC_APP === 'nota') {
  config.resolver.resolveRequest = (contexto, nome, plataforma) =>
    ['expo-location', 'expo-task-manager'].includes(nome)
      ? { type: 'sourceFile', filePath: require.resolve('./sem-localizacao-modulo.js') }
      : contexto.resolveRequest(contexto, nome, plataforma);
}

module.exports = config;
