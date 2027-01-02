import { existsSync, readdirSync } from 'fs';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import base from '../../app.json';
import { celular, servidor } from './celular';

// O instalador da Nota (#126): só a emissão, com o próprio cliente e a própria volta do login. O valor de
// EXPO_PUBLIC_APP entra no build, então o teste liga a variável antes de carregar as telas.
const config = (app?: string) => {
  process.env.EXPO_PUBLIC_APP = app;
  if (!app) delete process.env.EXPO_PUBLIC_APP;
  return require('../../app.config.js')({ config: base.expo });
};

const respostas = (url: string) => {
  if (url.endsWith('get_token')) return { json: { access_token: 'a', refresh_token: 'r', expires_in: 3600 } };
  // sem o certificado, o Início o pede no lugar de Criar nota
  if (url.includes('posso_emitir')) return { json: { message: { pode: true, falta: [], caminho: 'Certificado próprio', emitente: null, certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null } } };
  if (url.endsWith('app_nativo.inicio')) return { json: { message: { marca: null, frete: true } } };
  return { json: { message: { situacao: 'Verificada' } } };
};

describe('as telas', () => {
  beforeAll(() => void (process.env.EXPO_PUBLIC_APP = 'nota'));
  afterAll(() => void delete process.env.EXPO_PUBLIC_APP);

  it('entra com o cliente da Nota e abre pela emissão, sem Frete nem Entidade', async () => {
    let pedido = new URLSearchParams();
    celular.abrirNavegador.mockImplementation(async (url, volta) => {
      pedido = new URLSearchParams(new URL(url, 'https://app.exemplo').searchParams.get('app')!);
      return { type: 'success', url: `${volta}?code=codigo-1&state=${pedido.get('state')}` };
    });
    servidor((p) => respostas(p.url));
    await renderRouter('./src/app', { initialUrl: '/entrar' });
    const entrar = await screen.findByRole('button', { name: 'Entrar' });
    await act(async () => fireEvent.press(entrar));

    expect((await screen.findAllByText('Criar nota')).length).toBeGreaterThan(0);
    expect(screen).toHavePathname('/inicio');
    expect(pedido.get('client_id')).toBe('bom-trecho-nota-app');
    expect(pedido.get('redirect_uri')).toBe('bomtrechonota://entrar');
    const opcoes = screen.getAllByRole('link').map((l) => (l.props.children as string) ?? '');
    expect(opcoes.join()).not.toMatch(/Frete|Entidade/);
    expect(screen.queryByText('Frete')).toBeNull();
    expect(screen.queryByText('Administro uma Entidade')).toBeNull();
  });

  // Toda tela da pasta do Frete, para uma tela nova não escapar da lista de src/app/_layout.tsx.
  const telas = readdirSync('src/app/frete').map((f) => `/frete/${f.replace('.tsx', '')}`.replace('/index', ''));
  it.each([...telas, '/entidade'])('%s não abre por link', async (tela) => {
    servidor((p) => respostas(p.url));
    await renderRouter('./src/app', { initialUrl: tela });
    await waitFor(() => expect(screen.getByText('Nota Fácil Caminhoneiro')).toBeTruthy());
    expect(screen).toHavePathname('/inicio'); // volta à entrada, que com a sessão guardada segue ao Início
  });
});

it('a localização no trajeto (#103) não registra tarefa nem pede permissão no app da Nota', async () => {
  const definir = jest.fn();
  const pedir = jest.fn();
  jest.doMock('expo-task-manager', () => ({ defineTask: definir }));
  jest.doMock('expo-location', () => ({ requestForegroundPermissionsAsync: pedir, hasStartedLocationUpdatesAsync: pedir }));
  process.env.EXPO_PUBLIC_APP = 'nota';
  jest.resetModules();
  const { TEM, ligar, desligar } = require('../../src/localizacao') as typeof import('../../src/localizacao');
  await ligar(false);
  await desligar(); // ao excluir a conta: sem o módulo nativo, não há o que parar
  delete process.env.EXPO_PUBLIC_APP;
  expect([TEM, definir.mock.calls.length, pedir.mock.calls.length]).toEqual([false, 0, 0]);
});

describe('o instalador', () => {
  it('o do Frete é o app.json, com o nome e o ícone dele', () => {
    const { icon, android, ios: _ios, ...resto } = config(); // o ios soma dados no manifesto de privacidade (lojas.test.ts)
    const { ios: _base, ...esperado } = base.expo;
    expect({ ...resto, icon: base.expo.icon, android: { ...android, adaptiveIcon: base.expo.android.adaptiveIcon } }).toEqual({ ...esperado, name: 'Fechou Frete' });
    const desenhos = [icon, ...Object.values(android.adaptiveIcon)].filter((v) => String(v).endsWith('.png'));
    expect([desenhos.length, ...desenhos.filter((d) => !existsSync(String(d)) || !String(d).includes('/frete/'))]).toEqual([4]);
    expect(config('frete')).toEqual(config());
  });

  it('o da Nota tem nome, identificador e link próprios, e não pede a localização', () => {
    const nota = config('nota');
    expect([nota.name, nota.scheme]).toEqual(['Nota Fácil Caminhoneiro', 'bomtrechonota']);
    expect([nota.android.package, nota.ios.bundleIdentifier]).toEqual(Array(2).fill('br.com.bomtrecho.nota.interno'));
    expect(JSON.stringify(nota.plugins)).not.toMatch(/coleta|chegada|Background|Foreground|expo-location/); // o resto está em lojas.test.ts
    expect(nota.android.blockedPermissions).toContain('android.permission.ACCESS_FINE_LOCATION');
    // Nem o aviso do Frete no celular (#121).
    expect(nota.plugins.find((p: unknown[]) => p[0] === 'expo-notifications')[1]).toEqual({ enableRemoteNotifications: false });
    expect(nota.android.blockedPermissions).toContain('android.permission.POST_NOTIFICATIONS');
    expect(nota.web).toEqual(base.expo.web);
  });

  it('nome de app errado para o build', () => {
    expect(() => config('Nota')).toThrow('EXPO_PUBLIC_APP');
  });
});
