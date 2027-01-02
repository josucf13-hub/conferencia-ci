import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { Linking } from 'react-native';

import { ondeEstou } from '../src/onde-estou';

// O mapa de verdade precisa de WebGL: aqui entra um dublê com a mesma interface, e ele é conferido no navegador.
let mockMapa: any;
jest.mock('../src/mapa-ao-abrir', () => ({
  Mapa: (props: any) => {
    const { View } = require('react-native');
    mockMapa = props;
    return <View testID="mapa" />;
  },
}));

// Formato de rota.frete.carga.sugerir_ponto e marcar_ponto (rota/frete/test_ponto.py). Locais FICTÍCIOS.
const sugerido = { latitude: -16.68, longitude: -49.26, raio_m: 35000, area: '35 km', municipio: 'GOIANIA', uf: 'GO' };
const guardado = { endereco: 'Rodovia Fictícia, km 5', municipio: 'Goiânia', uf: 'GO', latitude: -16.8, longitude: -49.4 };
const chamadas: { metodo: string; corpo?: any }[] = [];
type Resposta = unknown | ((corpo: any) => unknown);
function servidor(respostas: Record<string, Resposta>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    const corpo = init?.body ? JSON.parse(init.body) : undefined;
    chamadas.push({ metodo, corpo });
    const r = respostas[metodo] ?? {};
    const resposta = await (typeof r === 'function' ? r(corpo) : r);
    return { json: async () => (resposta instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: resposta.message })]) } : { message: resposta }) };
  }) as unknown as typeof fetch;
}
const botao = (name: string) => screen.getByRole('button', { name });
const publicar = async () => {
  await fireEvent.press(botao('Publicar no Mural'));
  await waitFor(() => expect(chamadas.at(-1)?.metodo).toBe('publicar'));
  return chamadas.at(-1)?.corpo.paradas;
};
const abrir = () => renderRouter('./src/app', { initialUrl: '/frete/publicar' });
const cep = async (texto: string) => fireEvent.changeText(await screen.findByLabelText('CEP da coleta'), texto);
const navegador = (geolocation: unknown) => Object.defineProperty(globalThis.navigator, 'geolocation', { value: geolocation, configurable: true });

it('sugere o ponto do CEP com o tamanho da área, a Empresa confirma, e mudar o CEP derruba a confirmação', async () => {
  servidor({ sugerir_ponto: { sugerido, guardados: [] }, publicar: new Error('Escolha a UF da coleta.') });
  const abriu = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  await abrir();
  await cep('74000-000');
  expect(await screen.findByText('O ponto sugerido é aproximado: este CEP cobre uma área de 35 km em volta dele. Marque o portão.')).toBeTruthy();
  expect(chamadas.filter((c) => !['entidades', 'meus'].includes(c.metodo))).toEqual([{ metodo: 'sugerir_ponto', corpo: { cep: '74000000' } }]);
  await fireEvent.press(screen.getByRole('link', { name: 'Abrir no mapa o ponto sugerido da coleta' }));
  expect(abriu).toHaveBeenCalledWith('https://www.google.com/maps/search/?api=1&query=-16.68,-49.26');
  expect((await publicar())[0].latitude).toBeUndefined(); // sugerido não é confirmado: o servidor recusa

  await fireEvent.press(botao('Usar o ponto sugerido na coleta'));
  expect(screen.getByText('Local da coleta confirmado: -16.68, -49.26')).toBeTruthy();
  expect((await publicar())[0]).toMatchObject({ cep: '74000000', latitude: -16.68, longitude: -49.26 });

  await cep('74000-001');
  expect(screen.queryByText(/Local da coleta confirmado/)).toBeNull();
  expect((await publicar())[0].latitude).toBeUndefined();
});

it('CEP sem ponto não trava: a Empresa cola do mapa, vê o aviso de longe e pode trocar', async () => {
  const aviso = 'O local marcado fica a 25 km do CEP 74000-000. Confira se o CEP e o local estão certos.';
  servidor({
    sugerir_ponto: { sugerido: null, guardados: [] },
    marcar_ponto: ({ colado }: any) => (colado.includes('goo.gl') ? new Error('Este link é encurtado ou não traz o ponto. Abra o link.') : { latitude: -16.9, longitude: -49.3, aviso }),
  });
  await abrir();
  await cep('74000000');
  expect(await screen.findByText('Não temos um ponto para este CEP. Marque o local da coleta de um destes jeitos.')).toBeTruthy();
  const campo = 'Localização da coleta copiada do mapa';
  await fireEvent.changeText(screen.getByLabelText(campo), 'https://maps.app.goo.gl/x');
  await fireEvent.press(botao('Usar a localização colada na coleta'));
  expect(await screen.findByText(/Este link é encurtado/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText(campo), '-16.9, -49.3');
  await fireEvent.press(botao('Usar a localização colada na coleta'));
  expect(await screen.findByText(aviso)).toBeTruthy();
  expect(chamadas.at(-1)).toEqual({ metodo: 'marcar_ponto', corpo: { cep: '74000000', colado: '-16.9, -49.3' } });
  await fireEvent.press(botao('Trocar o local da coleta'));
  expect(screen.queryByText(aviso)).toBeNull();
  expect(screen.getByLabelText(campo)).toBeTruthy();
});

it('o local guardado de outra Carga preenche o endereço e o ponto', async () => {
  servidor({ sugerir_ponto: { sugerido, guardados: [guardado] } });
  await abrir();
  await cep('74000000');
  await fireEvent.press(await screen.findByRole('button', { name: 'Usar o local guardado: Rodovia Fictícia, km 5' }));
  expect(screen.getByLabelText('Endereço da coleta').props.value).toBe('Rodovia Fictícia, km 5');
  expect((await publicar())[0]).toMatchObject({ municipio: 'Goiânia', uf: 'GO', latitude: -16.8, longitude: -49.4 });
});

it('usar onde estou manda a posição do aparelho; negada ou sem precisão, diz o que fazer', async () => {
  servidor({ sugerir_ponto: { sugerido, guardados: [] }, marcar_ponto: { latitude: -16.7, longitude: -49.3, aviso: null } });
  await abrir();
  await cep('74000000');
  await screen.findByText(/este CEP cobre/i);
  navegador({ getCurrentPosition: (_ok: unknown, nao: (e: unknown) => void) => nao({ code: 1 }) });
  await fireEvent.press(botao('Usar onde estou na coleta'));
  expect(await screen.findByText(/não deixou ver a localização.*cole a localização copiada do mapa/i)).toBeTruthy();
  navegador({ getCurrentPosition: (ok: (p: unknown) => void) => ok({ coords: { latitude: -16.7, longitude: -49.3, accuracy: 20 } }) });
  await fireEvent.press(botao('Usar onde estou na coleta'));
  expect(await screen.findByText('Local da coleta confirmado: -16.7, -49.3')).toBeTruthy();
  expect(chamadas.at(-1)?.corpo).toEqual({ cep: '74000000', latitude: -16.7, longitude: -49.3 });
});

it('posição com erro maior que o raio do check-in não serve, e a posição velha também não', async () => {
  const getCurrentPosition = jest.fn((ok: (p: unknown) => void) => ok({ coords: { latitude: -16.7, longitude: -49.3, accuracy: 20000 } }));
  navegador({ getCurrentPosition });
  await expect(ondeEstou()).rejects.toThrow(/não soube dizer onde você está/);
  expect((getCurrentPosition.mock.calls[0] as unknown[])[2]).toMatchObject({ enableHighAccuracy: true, maximumAge: 0 });
  navegador(undefined);
  await expect(ondeEstou()).rejects.toThrow(/localização/);
});

it('a resposta atrasada de um CEP anterior não troca a sugestão do CEP novo', async () => {
  let soltar = (_v: unknown) => {};
  servidor({ sugerir_ponto: ({ cep: c }: any) => (c === '74000000' ? new Promise((r) => (soltar = r)) : { sugerido: { ...sugerido, area: '150 m', raio_m: 120 }, guardados: [] }) });
  await abrir();
  await cep('74000000');
  await cep('01000000');
  expect(await screen.findByText('Este CEP cobre uma área de 150 m em volta do ponto sugerido. Confira no mapa se é o portão.')).toBeTruthy();
  await act(async () => soltar({ sugerido, guardados: [] }));
  expect(screen.queryByText(/35 km/)).toBeNull();
});

it('o CEP que mudou enquanto o servidor conferia o ponto antigo não fica confirmado, e nada do que se digitou se perde', async () => {
  let soltar = (_v: unknown) => {};
  servidor({ sugerir_ponto: { sugerido, guardados: [] }, marcar_ponto: () => new Promise((r) => (soltar = r)) });
  await abrir();
  await cep('74000000');
  await screen.findByText(/este CEP cobre/i);
  await fireEvent.changeText(screen.getByLabelText('Localização da coleta copiada do mapa'), '-16.7, -49.3');
  await fireEvent.press(botao('Usar a localização colada na coleta'));
  await fireEvent.changeText(screen.getByLabelText('Endereço da coleta'), 'Rua Nova, 1');
  await cep('74000001');
  await act(async () => soltar({ latitude: -16.7, longitude: -49.3, aviso: null }));
  expect(screen.queryByText(/Local da coleta confirmado/)).toBeNull();
  expect(screen.getByLabelText('Endereço da coleta').props.value).toBe('Rua Nova, 1');
});

it('avisa quando o CEP é de outro município, sem travar, e aceita o nome com acento', async () => {
  servidor({ sugerir_ponto: { sugerido, guardados: [] } });
  await abrir();
  await cep('74000000');
  await screen.findByText(/este CEP cobre/i);
  await fireEvent.changeText(screen.getByLabelText('Município da coleta'), 'Anápolis');
  expect(screen.queryByText(/é de GOIANIA/)).toBeNull(); // ainda falta a UF
  await fireEvent.changeText(screen.getByLabelText('UF da coleta'), 'go');
  expect(screen.getByText('O CEP 74000-000 é de GOIANIA/GO, e você escreveu Anápolis/GO. Confira o CEP e o município.')).toBeTruthy();
  await fireEvent.press(botao('Usar o ponto sugerido na coleta'));
  expect(screen.getByText(/é de GOIANIA/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Município da coleta'), 'Goiânia');
  expect(screen.queryByText(/é de GOIANIA/)).toBeNull();
  expect(screen.getByText(/Local da coleta confirmado/)).toBeTruthy();
});

it('o detalhe da Carga abre no mapa o ponto que o servidor mandou, e sem ponto só mostra o endereço', async () => {
  const parada = { ordem: 1, tipo: 'Coleta', cep: '74000000', municipio: 'Goiânia', uf: 'GO', endereco: 'Rua Fictícia, 10', janela_inicio: '2026-12-30 08:00:00', janela_fim: '2026-12-30 18:00:00', tem_internet: 1 };
  const carga = { name: 'CARGA-1', valor_anuncio: 'R$ 1,00, mais IBS e CBS, se houver', peso_kg: 25000, distancia_km: 780, valor: 1, piso: 1, adiantamento: 0, coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', minha: true, situacao: 'Publicada', paradas: [{ ...parada, latitude: -16.7, longitude: -49.3 }, { ...parada, ordem: 2, tipo: 'Entrega' }] };
  servidor({ ler: carga, candidatos: [], da_carga: [] });
  const abriu = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-1' });
  await fireEvent.press(await screen.findByRole('link', { name: 'Abrir no mapa o local da coleta' }));
  expect(abriu).toHaveBeenCalledWith('https://www.google.com/maps/search/?api=1&query=-16.7,-49.3');
  expect(screen.queryByRole('link', { name: 'Abrir no mapa o local da entrega' })).toBeNull();
});

it('o mapa abre no ponto do CEP, e o marcador arrastado vira o ponto confirmado, com o aviso de longe', async () => {
  const aviso = 'O local marcado fica a 60 km do CEP 74000-000. Confira se o CEP e o local estão certos.';
  servidor({
    sugerir_ponto: { sugerido, guardados: [] },
    marcar_ponto: ({ latitude, longitude }: any) => (latitude > 5 ? new Error('Este ponto fica fora do Brasil.') : { latitude, longitude, aviso: latitude < -17 ? aviso : null }),
    publicar: new Error('Escolha a UF da coleta.'),
  });
  await abrir();
  await cep('74000-000');
  expect(await screen.findByTestId('mapa')).toBeTruthy();
  expect(mockMapa).toMatchObject({ nome: 'coleta', centro: { latitude: -16.68, longitude: -49.26 }, raio: 35000 });

  await act(() => mockMapa.mover(-17.2, -49.3));
  expect(chamadas.at(-1)).toEqual({ metodo: 'marcar_ponto', corpo: { cep: '74000000', latitude: -17.2, longitude: -49.3 } });
  expect(await screen.findByText('Marcador em -17.2, -49.3. Falta confirmar.')).toBeTruthy();
  expect(screen.getByText(aviso)).toBeTruthy();
  expect((await publicar())[0].latitude).toBeUndefined(); // arrastar não é confirmar

  await act(() => mockMapa.mover(48.8, 2.3));
  expect(await screen.findByText('Este ponto fica fora do Brasil.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Usar o ponto do mapa na coleta' })).toBeNull(); // nem o ponto de antes vale

  await act(() => mockMapa.mover(-16.7, -49.3));
  await fireEvent.press(await screen.findByRole('button', { name: 'Usar o ponto do mapa na coleta' }));
  expect(screen.getByText('Local da coleta confirmado: -16.7, -49.3')).toBeTruthy();
  expect(screen.queryByTestId('mapa')).toBeNull();
  expect((await publicar())[0]).toMatchObject({ latitude: -16.7, longitude: -49.3 });
});

it('a resposta atrasada de um arrasto velho não troca o ponto do último', async () => {
  let soltar = (_v: unknown) => {};
  servidor({
    sugerir_ponto: { sugerido, guardados: [] },
    marcar_ponto: ({ latitude, longitude }: any) => (latitude === -16.1 ? new Promise((r) => (soltar = r)) : { latitude, longitude, aviso: null }),
  });
  await abrir();
  await cep('74000-000');
  await screen.findByTestId('mapa');
  await act(async () => void mockMapa.mover(-16.1, -49.1));
  await act(() => mockMapa.mover(-16.2, -49.2));
  await act(async () => soltar({ latitude: -16.1, longitude: -49.1, aviso: null }));
  expect(screen.getByText('Marcador em -16.2, -49.2. Falta confirmar.')).toBeTruthy();
});

it('sem o mapa, os outros jeitos bastam, e só um mapa fica aberto por vez', async () => {
  servidor({ sugerir_ponto: { sugerido, guardados: [] } });
  await abrir();
  await cep('74000-000');
  await screen.findByTestId('mapa');
  await act(() => mockMapa.falhou());
  expect(screen.queryByTestId('mapa')).toBeNull();
  expect(screen.getByText('O mapa não abriu. Marque o local da coleta de um dos jeitos abaixo.')).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Marcar a coleta sem arrastar no mapa' })).toBeTruthy();
  for (const nome of ['Usar o ponto sugerido na coleta', 'Usar onde estou na coleta', 'Usar a localização colada na coleta']) expect(botao(nome)).toBeTruthy();

  await fireEvent.press(botao('Abrir o mapa da coleta'));
  await screen.findByTestId('mapa');
  await fireEvent.changeText(screen.getByLabelText('CEP da entrega'), '01000-000');
  await waitFor(() => expect(mockMapa.nome).toBe('entrega'));
  expect(screen.getAllByTestId('mapa')).toHaveLength(1);
  expect(botao('Abrir o mapa da coleta')).toBeTruthy();
});

it('o pedaço do mapa vem do nosso servidor', async () => {
  servidor({ sugerir_ponto: { sugerido, guardados: [] } });
  await abrir();
  await cep('74000-000');
  await screen.findByTestId('mapa');
  // O Node do Jest não tem o FileReader que o navegador e o celular têm.
  (globalThis as any).FileReader = class {
    result = '';
    onload = () => {};
    readAsDataURL = async (b: Blob) => {
      this.result = `data:${b.type};base64,${Buffer.from(await b.arrayBuffer()).toString('base64')}`;
      this.onload();
    };
  };
  const pedidos: string[] = [];
  globalThis.fetch = jest.fn(async (url: string) => {
    pedidos.push(url);
    return url.includes('estilo') ? { ok: true, blob: async () => new Blob(['{}'], { type: 'application/json' }) } : { ok: false };
  }) as unknown as typeof fetch;
  expect(await mockMapa.buscar('estilo')).toBe('data:application/json;base64,e30=');
  await expect(mockMapa.buscar('letras/Noto Sans Bold/0-255')).rejects.toThrow();
  expect(pedidos).toEqual([
    '/api/method/rota.frete.mapa.pedaco?caminho=estilo',
    '/api/method/rota.frete.mapa.pedaco?caminho=letras%2FNoto%20Sans%20Bold%2F0-255',
  ]);
});
