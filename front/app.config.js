// Dois instaladores do mesmo projeto (#126). O app.json é o do Frete, com a emissão dentro; com EXPO_PUBLIC_APP=nota
// sai o da Nota, só com a emissão. A mesma variável escolhe as telas (SO_NOTA em src/servidor.native.ts): deixe-a
// ligada do prebuild ao fim do build. A web não usa nada disto. Sem localização na Nota: o plugin sai daqui, o código
// nativo sai por nota-sem-localizacao.js (npm run prebuild:nota) e o JavaScript por metro.config.js.
// Sem a permissão de push no iPhone; no Android quem tira é o blockedPermissions. O aviso do Frete não vem para cá (#121).
const SEM_NOTIFICACAO = { enableRemoteNotifications: false };
const CAMERA_DA_NOTA = 'Para ler o código de barras da DANFE.';

module.exports = ({ config }) => {
  const app = process.env.EXPO_PUBLIC_APP || 'frete';
  if (app === 'frete') {
    const android = Object.fromEntries(['foreground', 'background', 'monochrome'].map((p) => [`${p}Image`, `./assets/frete/android-icon-${p}.png`]));
    const { privacyManifests: m } = config.ios;
    // Só o Frete leva a localização do trajeto e o endereço de notificação do celular (a Nota não leva nenhum dos dois).
    const mais = ['PreciseLocation', 'DeviceID'].map((t) => ({ ...m.NSPrivacyCollectedDataTypes[0], NSPrivacyCollectedDataType: `NSPrivacyCollectedDataType${t}` }));
    return {
      ...config, name: 'Fechou Frete', icon: './assets/frete/icon.png',
      android: { ...config.android, adaptiveIcon: { ...android, backgroundColor: '#0B6B43' } },
      ios: { ...config.ios, privacyManifests: { ...m, NSPrivacyCollectedDataTypes: [...m.NSPrivacyCollectedDataTypes, ...mais] } },
    };
  }
  if (app !== 'nota') throw new Error(`EXPO_PUBLIC_APP é "frete" ou "nota", e não "${app}".`);
  return {
    ...config,
    scheme: 'bomtrechonota', // a volta do login: VOLTAS em rota/nucleo/app_nativo.py
    ios: { ...config.ios, bundleIdentifier: 'br.com.bomtrecho.nota.interno' },
    android: {
      ...config.android,
      package: 'br.com.bomtrecho.nota.interno',
      // O expo-notifications pede a de aviso sozinho. As de localização são de garantia: o módulo nem entra no build.
      blockedPermissions: [
        ...config.android.blockedPermissions,
        'android.permission.ACCESS_COARSE_LOCATION',
        'android.permission.ACCESS_FINE_LOCATION',
        'android.permission.FOREGROUND_SERVICE',
        'android.permission.FOREGROUND_SERVICE_LOCATION',
        'android.permission.POST_NOTIFICATIONS',
        'android.permission.RECEIVE_BOOT_COMPLETED',
      ],
    },
    plugins: config.plugins
      .filter((p) => p[0] !== 'expo-location')
      .map((p) => (p[0] === 'expo-notifications' ? [p[0], SEM_NOTIFICACAO] : p[1]?.cameraPermission ? [p[0], { ...p[1], cameraPermission: CAMERA_DA_NOTA }] : p)),
  };
};
