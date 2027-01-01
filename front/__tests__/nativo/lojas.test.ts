import { readFileSync } from 'fs';
import { join } from 'path';

import base from '../../app.json';
import pacote from '../../package.json';

// O que vai para as lojas (#126): a configuração que o `expo prebuild` recebe, de cada app. Quem confere o resultado é
// a Apple e o Google na revisão, então aqui se confere o que o prebuild vai gerar, sem montar nada nativo.
const raiz = join(__dirname, '../..');
const config = (app: 'frete' | 'nota') => {
  process.env.EXPO_PUBLIC_APP = app;
  const c = require('../../app.config.js')({ config: base.expo });
  delete process.env.EXPO_PUBLIC_APP;
  return c;
};
const plugin = (c: any, nome: string) => c.plugins.find((p: unknown) => (Array.isArray(p) ? p[0] : p) === nome);

const LOCALIZACAO_DO_ANDROID = [
  'android.permission.ACCESS_COARSE_LOCATION',
  'android.permission.ACCESS_FINE_LOCATION',
  'android.permission.ACCESS_BACKGROUND_LOCATION',
  'android.permission.FOREGROUND_SERVICE',
  'android.permission.FOREGROUND_SERVICE_LOCATION',
];

describe('o app da Nota não tem localização', () => {
  const nota = config('nota');

  it('sem o plugin, sem permissão, sem texto no iPhone e sem serviço em primeiro plano', () => {
    expect(plugin(nota, 'expo-location')).toBeUndefined();
    expect(nota.android.blockedPermissions).toEqual(expect.arrayContaining([...LOCALIZACAO_DO_ANDROID, 'android.permission.RECEIVE_BOOT_COMPLETED']));
    expect(JSON.stringify(nota)).not.toMatch(/localiza|NSLocation|UIBackgroundModes|isAndroidForegroundServiceEnabled/i);
  });

  it('o build tira expo-location e expo-task-manager do que é ligado ao app, nos dois sistemas', () => {
    const { semLocalizacao } = require('../../nota-sem-localizacao.js');
    const feito = semLocalizacao(pacote);
    expect(feito.expo.autolinking.exclude).toEqual(expect.arrayContaining(['expo-location', 'expo-task-manager']));
    expect(pacote).not.toHaveProperty('expo'); // o package.json do repositório é o do Frete
  });

  it('o JavaScript também não os carrega', () => {
    const resolver = (app: string, nome: string) => {
      process.env.EXPO_PUBLIC_APP = app;
      jest.resetModules();
      const { resolver: r } = require('../../metro.config.js');
      delete process.env.EXPO_PUBLIC_APP;
      const padrao = () => ({ type: 'padrao' });
      return (r.resolveRequest ?? padrao)({ resolveRequest: padrao }, nome, 'ios'); // sem o desvio, vale o resolvedor do Metro
    };
    for (const nome of ['expo-location', 'expo-task-manager']) {
      expect(resolver('nota', nome).filePath).toMatch(/sem-localizacao-modulo\.js$/);
      expect(resolver('frete', nome)).toEqual({ type: 'padrao' });
    }
    expect(resolver('nota', 'expo-camera')).toEqual({ type: 'padrao' });
  });
});

describe('o app do Frete', () => {
  const frete = config('frete');
  it('não pede a localização o tempo todo: só com o app aberto e serviço em primeiro plano', () => {
    expect(frete.android.blockedPermissions).toContain('android.permission.ACCESS_BACKGROUND_LOCATION');
    const [, opcoes] = plugin(frete, 'expo-location');
    expect(opcoes).toMatchObject({ locationAlwaysAndWhenInUsePermission: false, locationAlwaysPermission: false, isAndroidForegroundServiceEnabled: true });
    expect(opcoes.isAndroidBackgroundLocationEnabled).toBeFalsy();
  });
});

// Os motivos das APIs vêm do PrivacyInfo.xcprivacy de cada pacote nativo que o app leva (a Apple pode não ler os das
// bibliotecas estáticas: https://docs.expo.dev/guides/apple-privacy/). A fonte é o arquivo do pacote, e não este teste.
const motivos = (arquivo: string) => {
  const texto = readFileSync(join(raiz, 'node_modules', arquivo), 'utf8');
  return [...texto.matchAll(/<key>NSPrivacyAccessedAPIType<\/key>\s*<string>(\w+)<\/string>\s*<key>NSPrivacyAccessedAPITypeReasons<\/key>\s*<array>([\s\S]*?)<\/array>/g)].flatMap(
    ([, categoria, lista]) => [...lista.matchAll(/<string>([\w.]+)<\/string>/g)].map(([, m]) => `${categoria} ${m}`),
  );
};
const DOS_DOIS = ['expo-constants/ios', 'expo-file-system/ios', 'expo-notifications/ios', 'expo-application/ios', 'react-native/React/Resources', 'react-native/ReactCommon/cxxreact', 'react-native/ReactCommon/react/timing'];
const declarados = (c: any) =>
  c.ios.privacyManifests.NSPrivacyAccessedAPITypes.flatMap((a: any) => a.NSPrivacyAccessedAPITypeReasons.map((m: string) => `${a.NSPrivacyAccessedAPIType} ${m}`));

describe.each([
  ['Frete', config('frete'), [...DOS_DOIS, 'expo-task-manager/ios']],
  ['Nota', config('nota'), DOS_DOIS],
])('ios.privacyManifests do %s', (_nome, c, pacotes) => {
  it('traz o motivo de cada API de motivo obrigatório que os pacotes dele usam', () => {
    const exigidos = pacotes.flatMap((p) => motivos(`${p}/PrivacyInfo.xcprivacy`));
    expect(exigidos.length).toBeGreaterThan(0);
    expect(declarados(c)).toEqual(expect.arrayContaining(exigidos));
  });

  it('não rastreia a pessoa', () => {
    expect(c.ios.privacyManifests.NSPrivacyTracking).toBe(false);
    expect(c.ios.privacyManifests.NSPrivacyTrackingDomains).toEqual([]);
  });
});

it('só o Frete declara a localização do trajeto e o endereço de notificação', () => {
  const tipos = (c: any) => c.ios.privacyManifests.NSPrivacyCollectedDataTypes.map((t: any) => t.NSPrivacyCollectedDataType);
  expect(tipos(config('frete'))).toEqual(expect.arrayContaining(['NSPrivacyCollectedDataTypePreciseLocation', 'NSPrivacyCollectedDataTypeDeviceID']));
  expect(tipos(config('nota'))).not.toContain('NSPrivacyCollectedDataTypePreciseLocation');
  expect(tipos(config('nota'))).not.toContain('NSPrivacyCollectedDataTypeDeviceID');
});
