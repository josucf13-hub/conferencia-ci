// O código nativo da localização fora do app da Nota (#126): expo-location traz o serviço em primeiro plano e as
// permissões, e expo-task-manager os modos de segundo plano do iPhone. O Expo só lê esta lista no package.json, que é
// o do Frete no repositório; por isso o build da Nota roda `npm run prebuild:nota`, que a escreve na cópia de quem
// vai montar o app (EAS ou máquina de build), nunca para commitar.
const { readFileSync, writeFileSync } = require('fs');

const SEM = ['expo-location', 'expo-task-manager'];

const semLocalizacao = (pacote) => ({
  ...pacote,
  expo: { ...pacote.expo, autolinking: { ...pacote.expo?.autolinking, exclude: [...new Set([...(pacote.expo?.autolinking?.exclude ?? []), ...SEM])] } },
});

if (require.main === module) {
  if (process.env.EXPO_PUBLIC_APP !== 'nota') throw new Error('Rode com EXPO_PUBLIC_APP=nota: o app do Frete usa a localização.');
  const arquivo = require.resolve('./package.json');
  writeFileSync(arquivo, `${JSON.stringify(semLocalizacao(JSON.parse(readFileSync(arquivo, 'utf8'))), null, 2)}\n`);
}

module.exports = { semLocalizacao };
