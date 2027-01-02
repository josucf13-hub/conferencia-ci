import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { router } from 'expo-router';
import { Platform, StyleSheet } from 'react-native';

import { render } from '@testing-library/react-native';
import { Segurar } from '../src/pecas';
import { marca, subir } from '../src/rascunho';
import { apagarTudo, guardar, listar } from '../src/rascunho-guardado';
import { tamanhoDaFoto } from '../src/foto';
import { abrirViagem, comPendentes, conferirDacte, esperaODestino, falaDaParada, falaDoRegistro, guardarRegistro, type Viagem } from '../src/viagem';

// Formato de rota.frete.viagem (rota/frete/test_viagem.py). Valores FICTÍCIOS.
const mockCamera = { tirar: jest.fn() };
jest.mock('expo-camera', () => {
  const { useEffect, useImperativeHandle } = jest.requireActual('react');
  return {
    useCameraPermissions: () => [{ granted: true }, async () => ({ granted: true })],
    CameraView: ({ ref, onCameraReady }: any) => {
      useImperativeHandle(ref, () => ({ takePictureAsync: mockCamera.tirar, getAvailablePictureSizesAsync: async () => [] }));
      useEffect(() => onCameraReady(), []);
      return null;
    },
  };
});
const mockVoz = { falando: false, speak: jest.fn(), stop: jest.fn(async () => {}) };
jest.mock('expo-speech', () => ({ speak: (...a: unknown[]) => mockVoz.speak(...a), stop: () => mockVoz.stop(), isSpeakingAsync: async () => mockVoz.falando }));
jest.mock('expo-crypto', () => ({
  CryptoDigestAlgorithm: { SHA256: 'SHA-256' },
  digest: (a: string, b: Uint8Array<ArrayBuffer>) => jest.requireActual('node:crypto').webcrypto.subtle.digest(a, b),
  randomUUID: () => jest.requireActual('node:crypto').randomUUID(),
}));
// O armazém é um Map, e o `online` da janela, um EventTarget, como em nota-sem-sinal.test.tsx (o porquê está lá).
jest.mock('../src/rascunho-guardado', () => {
  const lista = new Map<string, Record<string, unknown>>();
  return {
    guardar: async (id: string, corpo: Record<string, unknown>) => void lista.set(id, corpo),
    listar: async () => [...lista].map(([id, corpo]) => ({ id, corpo })),
    remover: async (id: string) => void lista.delete(id),
    apagarTudo: async () => lista.clear(),
  };
});
const janela = new EventTarget();
Object.assign(globalThis, {
  addEventListener: janela.addEventListener.bind(janela),
  removeEventListener: janela.removeEventListener.bind(janela),
  dispatchEvent: janela.dispatchEvent.bind(janela),
});

const parada = (ordem: number, tipo: 'Coleta' | 'Entrega', mais = {}) => ({
  parada: `P${ordem}`, ordem, tipo, situacao: 'Pendente', cep: '74000-000', endereco: 'Rua Fictícia, 10', latitude: -16.68, longitude: -49.26,
  municipio: tipo === 'Coleta' ? 'Goiânia' : 'São Paulo', uf: tipo === 'Coleta' ? 'GO' : 'SP', janela_inicio: '2026-12-30 08:00:00', janela_fim: '2026-12-30 18:00:00',
  chegada: null, saida: null, ...mais,
});
const viagem: Viagem = {
  name: 'V1', frete: 'F1', carga: 'CARGA-1', situacao: 'A caminho da coleta', rota: 'Goiânia/GO para São Paulo/SP', faltam: [], dirijo: true,
  contratante_nome: 'EMBARCADORA FICTICIA', contratado: { nome: 'ZE DA ESTRADA' }, placas: 'ABC1D23', paradas: [parada(1, 'Coleta'), parada(2, 'Entrega')],
};
const chegada = { name: 'R1', hora: '2026-12-30 09:00:00', offline: 0, recebido_em: '2026-12-30 09:00:00', distancia_m: 40, contestavel: 0, motivos: '' };
const naColeta: Viagem = { ...viagem, situacao: 'Na coleta', paradas: [{ ...parada(1, 'Coleta'), situacao: 'Chegou', chegada }, parada(2, 'Entrega')] };

let chamadas: { metodo: string; corpo: any }[] = [];
let respostas: Record<string, unknown> = {};
let comSinal = true;
const agora = '2026-12-30 09:00:00.000000';
const posicao = (coords: object) => ({ getCurrentPosition: (ok: (p: unknown) => void) => ok({ coords: { latitude: -16.68, longitude: -49.26, accuracy: 10, speed: 0, ...coords } }) });
const navegador = (geolocation: unknown, permissions?: unknown) => {
  Object.defineProperty(globalThis.navigator, 'geolocation', { value: geolocation, configurable: true });
  Object.defineProperty(globalThis.navigator, 'permissions', { value: permissions, configurable: true });
};

beforeEach(async () => {
  await apagarTudo();
  chamadas = [];
  respostas = {};
  comSinal = true;
  navegador(posicao({}));
  mockCamera.tirar.mockReset().mockResolvedValue({ base64: 'data:image/jpeg;base64,Zm90bw==' }); // "foto"
  mockVoz.speak.mockClear();
  mockVoz.falando = false;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    if (!comSinal) throw new TypeError('Failed to fetch');
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = respostas[metodo] as any;
    if (r?.fora) return { status: r.fora, json: async () => ({}) };
    if (r?.recusa) return { json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: r.recusa })]) }) };
    return { json: async () => ({ message: r ?? {} }) };
  }) as unknown as typeof fetch;
});
const abrir = async (v: Viagem | null, url = '/frete/viagem') => {
  respostas.abrir = { agora, viagem: v };
  await renderRouter('./src/app', { initialUrl: url });
};
const botao = (name: string) => screen.findByRole('button', { name });
const segurar = async (name: string) => {
  const b = await botao(name);
  jest.useFakeTimers({ doNotFake: ['Date'] });
  await fireEvent(b, 'pressIn');
  await act(async () => void (await jest.advanceTimersByTimeAsync(1000)));
  jest.useRealTimers();
};
const registros = () => chamadas.filter((c) => c.metodo === 'registrar');

test('Cheguei é segurar por 1 segundo: o toque curto não faz nada, o aperto cortado avisa, e o leitor de tela ativa na hora', async () => {
  await abrir(viagem);
  const cheguei = await botao('Cheguei');
  expect(screen.getByText('Segure por 1 segundo para tirar a foto')).toBeTruthy();
  await fireEvent(cheguei, 'pressIn');
  await fireEvent(cheguei, 'pressOut', { nativeEvent: { type: 'touchend' } });
  await fireEvent.press(cheguei);
  expect(screen.queryByText('O aperto foi cortado. Segure de novo.')).toBeNull();
  await fireEvent(cheguei, 'pressIn');
  await fireEvent(cheguei, 'pressOut', { nativeEvent: { type: 'touchcancel' } }); // rolagem, ligação ou menu do celular
  expect(screen.getByText('O aperto foi cortado. Segure de novo.')).toBeTruthy();
  expect(screen.queryByText('Tirar a foto e registrar')).toBeNull();
  await fireEvent(cheguei, 'accessibilityAction', { nativeEvent: { actionName: 'activate' } });
  expect(await screen.findByText('Tirar a foto e registrar')).toBeTruthy();
});

test('a foto ao vivo vai com o hash, a posição e os relógios, e a tela passa para o Liberado', async () => {
  await abrir(viagem);
  await segurar('Cheguei');
  respostas.abrir = { agora, viagem: naColeta };
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  expect(await botao('Liberado')).toBeTruthy();
  const [{ corpo }] = registros();
  expect(corpo).toMatchObject({
    viagem: 'V1', parada: 'P1', tipo: 'Chegada', foto: 'Zm90bw==', posicao: { latitude: -16.68, longitude: -49.26, precisao: 10, simulada: false },
    foto_hash: '6187eb884a2243dbed3a648d69e5a1a538be022abc7d72d596fc0b1024fa3dab', relogios: { ancora: { servidor: agora } },
  });
  expect(Object.keys(corpo.relogios)).toEqual(['registro', 'ancora', 'envio']);
  expect(screen.getByText(/Chegada: 30\/12\/2026 09:00, a 40 m do local\. Vale sempre/)).toBeTruthy();
});

test('sem sinal a chegada e a saída ficam guardadas, a tela segue, e sobem na ordem quando o sinal volta', async () => {
  await abrir(viagem);
  await botao('Cheguei');
  comSinal = false;
  await segurar('Cheguei');
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  await segurar('Liberado');
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  expect(await screen.findByText(/Entrega em São Paulo/)).toBeTruthy();
  expect(screen.getByText(/^Carregado\./)).toBeTruthy();
  expect(screen.getAllByText(/está guardado neste aparelho.*com a hora em que você registrou/)).toHaveLength(1);
  expect(registros()).toHaveLength(0);

  comSinal = true;
  await act(async () => void globalThis.dispatchEvent(new Event('online')));
  await waitFor(() => expect(registros().map((c) => c.corpo.tipo)).toEqual(['Chegada', 'Saída']));
  expect(new Set(registros().map((c) => c.corpo.id_local)).size).toBe(2);
});

test('sem sinal desde a abertura, a Viagem abre da cópia do aparelho', async () => {
  await abrir(viagem);
  await botao('Cheguei');
  await screen.unmount();
  comSinal = false;
  await renderRouter('./src/app', { initialUrl: '/frete/viagem' });
  expect(await botao('Cheguei')).toBeTruthy();
});

test('noutra tela, o aviso do topo diz que a chegada guardada vai sozinha', async () => {
  await guardar('r1', { metodo: 'rota.frete.viagem.registrar', registro: { relogio: 1, corrido: 1, execucao: 'a' }, corpo: { viagem: 'V1' } });
  comSinal = false;
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText(/está guardado neste aparelho/)).toBeTruthy();
  expect(await screen.findByText('Minha Viagem')).toBeTruthy(); // e a Viagem abre daqui, mesmo sem resposta do servidor
});

test('o registro recusado diz o motivo e pode ser apagado', async () => {
  await abrir(viagem);
  await segurar('Cheguei');
  respostas.registrar = { recusa: 'A foto chegou diferente da que o aparelho tirou.' };
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  await fireEvent.press(await botao('Apagar o registro recusado'));
  await fireEvent.press(await botao('Sim, apagar'));
  expect(await botao('Cheguei')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Apagar o registro recusado' })).toBeNull();
});

test('sem a localização a pessoa escolhe: tenta de novo ou registra assim mesmo', async () => {
  navegador({ getCurrentPosition: (_: unknown, nao: (e: unknown) => void) => nao({ code: 2 }) });
  await abrir(viagem);
  await segurar('Cheguei');
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  expect(await screen.findByText(/não informou a localização/)).toBeTruthy();
  expect(registros()).toHaveLength(0);
  await fireEvent.press(await botao('Registrar sem a localização'));
  await waitFor(() => expect(registros()[0].corpo.posicao).toBeNull());
});

test('com o caminhão andando fica só a placa da próxima Parada com o Ouvir, e a foto não registra', async () => {
  let mover = (_: unknown) => {};
  const geo = { ...posicao({ speed: 20 }), watchPosition: (ver: (p: unknown) => void) => ((mover = ver), 1), clearWatch: () => {} };
  navegador(geo, { query: async () => ({ state: 'granted' }) });
  await abrir(viagem);
  await segurar('Cheguei');
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  expect(await screen.findByText(/Pare em local seguro/)).toBeTruthy();
  expect(registros()).toHaveLength(0);
  await fireEvent.press(await botao('Voltar sem registrar'));
  await act(async () => mover({ coords: { latitude: -16.7, longitude: -49.26, accuracy: 10, speed: 20 } }));
  expect(screen.getAllByRole('button').map((b) => b.props.accessibilityLabel ?? b.props['aria-label'])).toEqual(['Ouvir esta placa']);
  // a data só aparece quando não é hoje, e um dia o relógio chega na do teste
  for (const linha of ['Goiânia/GO', /^Coleta até (30\/12\/2026 )?18:00\.$/, 'Faltam 2,2 km em linha reta.']) expect(screen.getByText(linha)).toBeTruthy();
});

test('Ouvir lê a placa em português e diz qual é; as setas mudam de placa', async () => {
  await abrir({ ...naColeta, faltam: ['Vale-Pedágio'] });
  await fireEvent.press(await botao('Ouvir esta placa'));
  await waitFor(() => expect(mockVoz.speak).toHaveBeenCalledWith(expect.stringMatching(/^Coleta em Goiânia.*Não carregue ainda.*Placa 1 de 2\.$/), expect.objectContaining({ language: 'pt-BR' })));
  await fireEvent.press(await botao('Próxima placa'));
  expect(screen.getByText('2 de 2')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Liberado' })).toBeNull();
});

test('sem o CIOT não há botão de saída nem de chegada', async () => {
  await abrir({ ...viagem, situacao: 'Atribuída', faltam: ['CIOT'] });
  expect(await screen.findByText(/Falta o CIOT deste Frete/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Cheguei' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Sair para a coleta' })).toBeNull();
});

const carregado = (nota: Viagem['nota'], mais: Partial<Viagem> = {}): Viagem => ({
  ...viagem, situacao: 'Carregado', nota, ...mais,
  paradas: [{ ...parada(1, 'Coleta'), situacao: 'Saiu', chegada, saida: { ...chegada, name: 'R2' } }, parada(2, 'Entrega')],
});
const rascunho = { situacao: 'Rascunho', autorizada: false, nome: 'NOTA-1', motivo: null };
const autorizada = { ...rascunho, situacao: 'Autorizada', autorizada: true };

test('carregado e sem os documentos, a tela manda esperar, leva à Nota, e não oferece Iniciar trajeto nem Cheguei', async () => {
  await abrir(carregado({ ...rascunho, situacao: 'Só CT-e autorizado', motivo: 'Falta a averbação.' }));
  expect(await screen.findByText(/Não saia ainda: aguardando documentos/)).toBeTruthy();
  expect(screen.getByText('Nota: Só CT-e autorizado. Falta a averbação.')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Abrir a Nota' }).props.href ?? '/nota?nome=NOTA-1').toContain('NOTA-1');
  for (const nome of ['Iniciar trajeto', 'Cheguei', 'Montar a Nota']) expect(screen.queryByRole('button', { name: nome })).toBeNull();
});

test('autorizados os documentos, Iniciar trajeto é segurar, e a entrega vem depois', async () => {
  await abrir(carregado(autorizada));
  expect(screen.queryByRole('button', { name: 'Cheguei' })).toBeNull();
  respostas.iniciar_trajeto = { agora, viagem: carregado(autorizada, { situacao: 'Em trânsito' }) };
  respostas.abrir = respostas.iniciar_trajeto;
  await segurar('Iniciar trajeto');
  expect(await botao('Cheguei')).toBeTruthy();
  const { corpo } = chamadas.find((c) => c.metodo === 'iniciar_trajeto')!;
  expect(corpo).toMatchObject({ viagem: 'V1', id_local: expect.any(String), relogios: { ancora: { servidor: agora } } });
});

test('sem sinal na estrada, Iniciar trajeto e a chegada à entrega ficam guardados e sobem nesta ordem', async () => {
  await abrir(carregado(autorizada));
  await botao('Iniciar trajeto');
  comSinal = false;
  await segurar('Iniciar trajeto');
  await segurar('Cheguei');
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  expect(await botao('Comprovar a entrega')).toBeTruthy();
  comSinal = true;
  await act(async () => void globalThis.dispatchEvent(new Event('online')));
  await waitFor(() => expect(chamadas.map((c) => c.metodo).filter((m) => m !== 'abrir')).toEqual(['iniciar_trajeto', 'registrar']));
});

test.each([[null, 'Montar a Nota'], [{ ...rascunho, situacao: 'Cancelada' }, 'Montar outra Nota']])('sem Nota que valha, quem dirige pede: %p', async (nota, texto) => {
  await abrir(carregado(nota));
  respostas.abrir = { agora, viagem: carregado(rascunho) };
  await fireEvent.press(await botao(texto));
  expect(await screen.findByText('Nota: Rascunho.')).toBeTruthy();
  expect(chamadas.find((c) => c.metodo === 'montar')?.corpo).toEqual({ viagem: 'V1' });
});

test('faltando o Vale-Pedágio, a tela diz que a Nota espera por ele', async () => {
  await abrir(carregado(null, { faltam: ['Vale-Pedágio'] }));
  expect(await screen.findByText(/Não saia ainda: falta Vale-Pedágio/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Montar a Nota' })).toBeNull();
});

test('a Empresa vê a situação da Nota, sem o caminho para abrir', async () => {
  await abrir(carregado({ situacao: 'Autorizada', autorizada: true }, { dirijo: false }), '/frete/viagem?f=F1');
  expect(await screen.findByText('Nota: Autorizada. Documentos autorizados.')).toBeTruthy();
  expect(screen.queryByRole('link', { name: 'Abrir a Nota' })).toBeNull();
});

test('a Empresa vê as Paradas com a hora, a marca offline e a foto, sem botão de registrar', async () => {
  const r = { ...chegada, offline: 1, recebido_em: '2026-12-30 12:00:00', contestavel: 1, motivos: 'Sem sinal' };
  await abrir({ ...naColeta, dirijo: false, paradas: [{ ...naColeta.paradas[0], chegada: r }, naColeta.paradas[1]] }, '/frete/viagem?f=F1');
  expect(await screen.findByText(/Offline: feito sem sinal e recebido em 30\/12\/2026 12:00\. Pode ser contestado: sem sinal\./)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Ver a foto da chegada na coleta' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Liberado' })).toBeNull();
  expect(chamadas.find((c) => c.metodo === 'abrir')?.corpo).toEqual({ frete: 'F1' });
});

const estadia = {
  name: 'F1-P1', situacao: 'Valendo', valor: 300, horas: 9, capacidade_kg: 30000, valor_tonelada_hora: 2.5, carencia_horas: 5, desconto_horas: 5,
  contestavel: 1, motivos: 'Saída: Fora do raio', contestar_ate: '2027-01-01 18:00:00', pode_contestar: true, contestacao: null, decidir_ate: null, resposta: null,
};
const liberado = (dela: object) => ({ ...naColeta, situacao: 'Carregado', paradas: [{ ...naColeta.paradas[0], situacao: 'Concluída', saida: { ...chegada, name: 'R2' }, estadia: { ...estadia, ...dela } }, naColeta.paradas[1]] });

test('a Empresa vê a conta da Estadia e contesta com o motivo', async () => {
  await abrir({ ...liberado({}), dirijo: false }, '/frete/viagem?f=F1');
  expect(await screen.findByText(/Estadia: R\$\s300,00\. Ainda não está em Nota/)).toBeTruthy();
  expect(screen.getByText(/9 h parado, menos 5 h, vezes 30 t de capacidade, vezes R\$\s2,50 por tonelada e hora/)).toBeTruthy();
  expect(screen.getByText('Você pode contestar até 01/01/2027 18:00.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Contestar a Estadia' }));
  await fireEvent.changeText(screen.getByLabelText('Por que a espera registrada não está certa?'), 'Chegou às 14h.');
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar a contestação' }));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'contestar')?.corpo).toEqual({ estadia: 'F1-P1', motivo: 'Chegou às 14h.' }));
});

test('a Empresa contesta a capacidade até o caminhão sair daquela Parada', async () => {
  const capacidade = { capacidade_kg: 30000, por_hora: 75, carencia_horas: 5, contestacao: null, saiu: false, pode_contestar: true };
  await abrir({ ...naColeta, dirijo: false, paradas: [{ ...naColeta.paradas[0], capacidade }, naColeta.paradas[1]] }, '/frete/viagem?f=F1');
  expect(await screen.findByText(/Leva 30 t\. Depois de 5 horas parado na coleta ou na entrega, cada hora custa R\$\s75,00/)).toBeTruthy();
  expect(screen.getByText(/conteste antes de o caminhão sair da coleta/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Contestar a capacidade' }));
  await fireEvent.changeText(screen.getByLabelText('Por que a capacidade não está certa?'), 'É de 25 t.');
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar a contestação da capacidade' }));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'contestar_capacidade')?.corpo).toEqual({ viagem: 'V1', parada: naColeta.paradas[0].parada, motivo: 'É de 25 t.' }));
});

test('contestada a capacidade, o Contratado manda a foto do documento, que a Empresa não vê', async () => {
  mockCamera.tirar.mockResolvedValue({ base64: 'Zm90bw==' });
  const dele = { situacao: 'Contestada', motivos: '', contestar_ate: null, pode_contestar: false, contestacao_da_capacidade: 'É de 25 t.', decidir_ate: '2027-01-06 23:59:59', documentos: 1, pode_mandar_documento: true };
  await abrir({ ...liberado(dele), dirijo: false }, '/frete/viagem?f=F1');
  expect(await screen.findByText('A plataforma decide pelo documento do caminhão até 06/01/2027 23:59.')).toBeTruthy();
  expect(screen.getByText('1 foto do documento enviada. Só a plataforma e quem mandou abrem.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Mandar outra foto' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Tirar a foto e registrar' }));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'mandar_documento')?.corpo).toEqual({ estadia: 'F1-P1', foto: 'Zm90bw==', foto_hash: expect.stringMatching(/^[0-9a-f]{64}$/) }));
});

const dacteGuardado = async () => (await listar()).some((r) => r.id === 'dacte');
const ate = async (pronto: () => Promise<boolean>) => {
  for (let i = 0; i < 100 && !(await pronto()); i++) await act(() => new Promise<void>((ok) => setTimeout(ok, 10)));
  expect(await pronto()).toBe(true);
};
const comDacte = { ...naColeta, situacao: 'Em trânsito', so_dirijo: true, contratado: null, nota: { autorizada: true, dacte: 'D1' } } as unknown as Viagem;

test('o Motorista lê que a abertura fica registrada, abre o DACTE dentro do app e o registro sobe com a hora', async () => {
  respostas = { dacte: { dacte: 'D1', paginas: ['UDE='] }, abriu: { agora } };
  await abrir(comDacte);
  await ate(dacteGuardado);
  expect((await listar()).find((r) => r.id === 'dacte')?.corpo).toEqual({ copia: true, viagem: 'V1', dacte: 'D1', paginas: ['UDE='] });
  comSinal = false; // na estrada, sem sinal
  await fireEvent.press(await screen.findByRole('button', { name: 'Mostrar na fiscalização' }));
  expect(screen.getByText(/Cada abertura fica registrada, com o seu nome, o dia e a hora, e aparece para o dono do caminhão/)).toBeTruthy();
  expect(screen.getByText(/não consegue impedir foto ou captura da tela/)).toBeTruthy();
  expect(screen.queryByLabelText('DACTE, página 1 de 1')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Abrir e registrar' }));
  expect((await screen.findByLabelText('DACTE, página 1 de 1')).props.source).toEqual({ uri: 'data:image/png;base64,UDE=' });
  const [guardada] = (await listar()).filter((r) => r.corpo.metodo);
  expect(guardada.corpo).toMatchObject({ metodo: 'rota.frete.fiscalizacao.abriu', corpo: { viagem: 'V1' }, ancora: { servidor: agora } });
  comSinal = true;
  await subir();
  const enviado = chamadas.filter((c) => c.metodo === 'abriu').at(-1)!.corpo as { id_local: string; relogios: object };
  expect(enviado).toMatchObject({ viagem: 'V1', id_local: guardada.id });
  expect(Object.keys(enviado.relogios).sort()).toEqual(['ancora', 'envio', 'registro']);
});

test.each([503, 429])('com o servidor fora (%p), a Viagem abre da cópia, que continua no aparelho com o DACTE', async (fora) => {
  comSinal = true;
  respostas = { ...respostas, abrir: { agora, viagem: comDacte }, dacte: { dacte: 'D1', paginas: ['UDE='] } };
  await abrirViagem();
  await ate(dacteGuardado);
  respostas = { ...respostas, abrir: { fora } };
  expect((await abrirViagem())!.name).toBe(comDacte.name);
  expect(await dacteGuardado()).toBe(true);
});

test('a cópia do DACTE sai do aparelho na entrega sem sinal, no cancelamento e quando a pessoa deixa de dirigir', async () => {
  const baixar = async () => {
    respostas = { ...respostas, abrir: { agora, viagem: comDacte }, dacte: { dacte: 'D1', paginas: ['UDE='] } };
    await abrirViagem();
    await ate(dacteGuardado);
  };
  comSinal = true;
  await baixar();
  respostas = { ...respostas, abrir: { agora, viagem: { ...comDacte, situacao: 'Cancelada', nota: { autorizada: true } } } };
  await abrirViagem('F1');
  expect(await dacteGuardado()).toBe(false);
  await baixar();
  respostas = { ...respostas, abrir: { agora, viagem: null } };
  await conferirDacte(); // em outra tela
  expect(await dacteGuardado()).toBe(false);
  await baixar();
  respostas = { ...respostas, abrir: { recusa: 'Esta Viagem não é sua.' } };
  await expect(abrirViagem('F1')).rejects.toThrow();
  expect(await dacteGuardado()).toBe(false);

  const naEntrega = { ...comDacte, situacao: 'Na entrega', paradas: [{ ...comDacte.paradas[0], situacao: 'Concluída' }, { ...comDacte.paradas[1], situacao: 'Chegou', chegada, canhoto: chegada }] } as Viagem;
  respostas = { ...respostas, abrir: { agora, viagem: naEntrega } };
  await abrirViagem();
  await ate(dacteGuardado);
  comSinal = false;
  await guardarRegistro(naEntrega, naEntrega.paradas[1], 'Zm90bw==', marca(), null as never);
  expect((await abrirViagem())!.situacao).toBe('Entregue');
  expect(await dacteGuardado()).toBe(false);
});

test('no navegador nenhuma cópia do DACTE fica guardada', async () => {
  const web = jest.replaceProperty(Platform, 'OS', 'web');
  respostas = { abrir: { agora, viagem: comDacte }, dacte: { dacte: 'D1', paginas: ['UDE='] } };
  await abrirViagem();
  web.restore();
  expect(chamadas.some((c) => c.metodo === 'dacte')).toBe(false);
  expect(await dacteGuardado()).toBe(false);
});

test('quem não é o Motorista não tem o botão; o dono do caminhão lê quem abriu e quando', async () => {
  const aberturas = [{ name: 'A1', nome: 'JOSE DO VOLANTE', hora: '2026-12-30 10:00:00', offline: 1, relogio_alterado: 0 }];
  await abrir({ ...naColeta, dirijo: false, atribuo: false, nota: { autorizada: true, situacao: 'Autorizada' }, aberturas }, '/frete/viagem?f=F1');
  expect(await screen.findByText('JOSE DO VOLANTE, em 30/12/2026 10:00, sem sinal.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Mostrar na fiscalização' })).toBeNull();
});

test('quem emite vê o prazo da Nota da Estadia e abre (#106)', async () => {
  const pronta = { situacao: 'Pronta para emitir', emitir_ate: '2027-01-04 18:00:00' };
  await abrir({ ...liberado({ nota: { ...pronta, nota: 'NOTA-9' } }), dirijo: false }, '/frete/viagem?f=F1');
  expect(await screen.findByText('Falta emitir a Nota da Estadia na coleta, até 04/01/2027 18:00.')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Abrir a Nota da Estadia na coleta' })).toBeTruthy();
});

test('quem contratou vê só a situação da Nota da Estadia (#106)', async () => {
  await abrir({ ...liberado({ nota: { situacao: 'Pronta para emitir' } }), dirijo: false }, '/frete/viagem?f=F1');
  expect(await screen.findByText('Nota só da Estadia: Pronta para emitir.')).toBeTruthy();
  expect(screen.queryByText(/Falta emitir/)).toBeNull();
});

test('quem dirige vê a Estadia que está na Nota, sem contestar; sem ela, nada aparece', async () => {
  await abrir(liberado({ situacao: 'No documento', contestavel: 0, motivos: '', contestar_ate: null, pode_contestar: false }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Próxima placa' })); // a da entrega vem primeiro
  expect(await screen.findByText(/Estadia: R\$\s300,00\. Já está na Nota\./)).toBeTruthy();
  expect(screen.getByText(/não aceita contestação/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Contestar a Estadia' })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Placa anterior' }));
  expect(screen.queryByText(/Estadia/)).toBeNull(); // a da entrega ainda não tem
});

test('com o caminhão na coleta, a tela diz desde quando a Estadia conta', async () => {
  const contando = { ...estadia, name: undefined, situacao: 'Contando', valor: 0, horas: 2, conta_desde: '2026-12-30 14:00:00', pode_contestar: false };
  await abrir({ ...naColeta, paradas: [{ ...naColeta.paradas[0], estadia: contando }, naColeta.paradas[1]] });
  expect(await screen.findByText('A Estadia começa a contar em 30/12/2026 14:00, com 5 h de espera.')).toBeTruthy();
});

test('andando, a frase da placa cabe em 120 caracteres até com o maior nome de município', () => {
  const longa = parada(2, 'Entrega', { municipio: 'Vila Bela da Santíssima Trindade', uf: 'MT' });
  expect(falaDaParada(viagem, longa, 1_234_000).length).toBeLessThanOrEqual(120);
});

test('a Parada que terminou não manda mais ir até lá', () => {
  const longe = 246_000;
  for (const situacao of ['Concluída', 'Concluída com ressalva', 'Recusada']) expect(falaDaParada(viagem, parada(1, 'Coleta', { situacao }), longe)).toMatch(new RegExp(`^Coleta em [^.]+\\. ${situacao}\\.$`));
  expect(falaDaParada(viagem, parada(1, 'Coleta'), longe)).toContain('Faltam 246 km');
});

test('o registro guardado de outra Viagem, ou repetido, não muda a tela', () => {
  const guardado: any = { registro: { relogio: 0 }, corpo: { viagem: 'V1', parada: 'P1', tipo: 'Chegada' } };
  expect(comPendentes(viagem, [{ ...guardado, corpo: { ...guardado.corpo, viagem: 'V2' } }])).toEqual(viagem);
  expect(comPendentes(viagem, [guardado, guardado]).situacao).toBe('Na coleta');
  expect(falaDoRegistro({ hora: '2026-12-30 09:00:00' })).toMatch(/guardado neste aparelho/);
});

test('a foto sai no menor tamanho que ainda mostra a placa', () => {
  expect(tamanhoDaFoto(['4032x3024', '640x480', '1920x1080', '1280x720', 'Photo'])).toBe('1280x720');
  expect(tamanhoDaFoto(['Photo'])).toBeUndefined();
});

// --- entrega, comprovante e conclusão (#102) ---
const feita = { ...parada(1, 'Coleta'), situacao: 'Concluída', chegada, saida: { ...chegada, name: 'R2' } };
const naEntrega = (mais = {}): Viagem => ({ ...viagem, situacao: 'Na entrega', paradas: [feita, { ...parada(2, 'Entrega'), situacao: 'Chegou', chegada: { ...chegada, name: 'R3' }, ...mais }] });
const canhoto = { ...chegada, name: 'R4', recebedor_nome: 'Maria da Doca', recebedor_cpf: '123' };

test('na entrega o Liberado espera o canhoto: nome, 3 números do CPF e a foto, que ficam no aparelho sem sinal', async () => {
  await abrir(naEntrega());
  await segurar('Comprovar a entrega');
  expect(screen.queryByRole('button', { name: 'Liberado' })).toBeNull();
  await fireEvent.press(await botao('Fotografar o canhoto'));
  expect(screen.getByRole('alert')).toHaveTextContent(/nome de quem recebeu/);
  await fireEvent.changeText(screen.getByLabelText('Nome de quem recebeu'), 'Maria da Doca');
  await fireEvent.changeText(screen.getByLabelText('3 primeiros números do CPF'), '123.456.789-09');
  expect(screen.getByLabelText('3 primeiros números do CPF').props.value).toBe('123');
  await fireEvent.press(await botao('Fotografar o canhoto'));
  comSinal = false;
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  await screen.findByText(/Recebido por Maria da Doca, CPF que começa com 123/);
  await botao('Liberado');
  comSinal = true;
  respostas.abrir = { agora, viagem: naEntrega({ canhoto }) };
  await act(async () => void janela.dispatchEvent(new Event('online')));
  await waitFor(() => expect(registros()).toHaveLength(1));
  expect(registros()[0].corpo).toMatchObject({ tipo: 'Canhoto', nome: 'Maria da Doca', cpf_inicio: '123', parada: 'P2' });
  await screen.findByRole('link', { name: 'Ver a foto do canhoto' });
});

test('com a confirmação do Recebedor o caminhão já pode ser liberado, e a ressalva aparece', async () => {
  await abrir(naEntrega({ confirmacao: { hora: '2026-12-30 09:20:00', recebedor_nome: 'Maria da Doca', ressalva: 'Dois sacos rasgados' } }));
  await botao('Liberado');
  screen.getByText(/Confirmada no app em .*Recebido por Maria da Doca\. Ressalva: Dois sacos rasgados/);
});

test('depois da última entrega a tela continua na Viagem e pede para encerrar o MDF-e na Nota', async () => {
  const nota = { situacao: 'Autorizada', autorizada: true, nome: 'N1', mdfe_aberto: true };
  const entregue = naEntrega({ canhoto, situacao: 'Concluída', saida: { ...chegada, name: 'R5' } });
  await abrir({ ...naEntrega({ canhoto }), nota });
  await segurar('Liberado');
  respostas.abrir = { agora, viagem: { ...entregue, situacao: 'Entregue', nota } };
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  await screen.findByText(/toque em Descarreguei/);
  screen.getByRole('link', { name: 'Abrir a Nota' });
  expect(chamadas.filter((c) => c.metodo === 'abrir').pop()!.corpo).toEqual({ frete: 'F1' });
});

test('com outra carga no caminhão, a que terminou não manda encerrar o MDF-e que ainda leva a outra (#117)', async () => {
  const entregue = naEntrega({ canhoto, situacao: 'Concluída', saida: { ...chegada, name: 'R5' } });
  await abrir({
    ...entregue, situacao: 'Entregue', nota: { situacao: 'Autorizada', autorizada: true, nome: 'N1', mdfe_aberto: true },
    dividida: { aberta: false, mais_uma: true, com_duas: true, gera_o_ciot: true },
  });
  await screen.findByText(/Se ele também leva a outra carga, deixe aberto até ela terminar/);
  expect(screen.queryByText(/A entrega terminou e o MDF-e ainda está aberto\. Abra a Nota/)).toBeNull();
});

test('a Empresa envia o XML e pede outro link; quem dirige não vê o e-mail do destinatário', async () => {
  const convite = { razao_social: 'MERCADO FICTICIO', tem_email: true, enviado_em: '2026-12-30 08:00:00', usado: false, pode_reenviar: true };
  await abrir({ ...naEntrega({ recebedor: { ...convite, email: 'doca@exemplo.com' } }), dirijo: false }, '/frete/viagem?f=F1');
  await screen.findByText(/Link enviado a MERCADO FICTICIO, em doca@exemplo.com/);
  await botao('Trocar o XML da NF-e');
  await fireEvent.press(await botao('Enviar o link de novo'));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'reenviar')?.corpo).toEqual({ viagem: 'V1', parada: 'P2' }));
});

test('com a carga recusada, o Liberado só aparece quando ela tem destino (#111)', async () => {
  const entrega = (recusa: object, mais = {}) => naEntrega({ ...mais, recusa });
  const espera = { recusaram: 'Total', situacao: 'Com a Empresa' };
  expect(esperaODestino(entrega(espera).paradas[1])).toMatch(/ainda não tem destino/);
  expect(esperaODestino(entrega({ ...espera, situacao: 'Recebida' }, { canhoto }).paradas[1])).toBeUndefined();

  await abrir(entrega({ recusaram: 'Parcial', situacao: 'Oferta feita' }, { canhoto }));
  expect(await screen.findByText(/a parte recusada ainda não tem destino/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Liberado' })).toBeNull();
});

test('com destino, o Liberado volta sem comprovante, ou diz o MDF-e que falta (#111)', async () => {
  const comDestino = (falta?: string) => naEntrega({ sem_comprovante: true, recusa: { recusaram: 'Total', situacao: 'Com destino', falta } });
  expect(esperaODestino(comDestino('Falta o MDF-e novo.').paradas[1])).toBe('Falta o MDF-e novo.');
  await abrir(comDestino());
  expect(await botao('Liberado')).toBeTruthy();
});

// Várias coletas (#115): o caminhão sai de cada cidade com documento.
const anapolis = { municipio: 'Anápolis', uf: 'GO' };
const carregou = (segunda: object, nota: object | null, situacao = 'Carregado'): Viagem => ({
  ...viagem, situacao, nota: nota as Viagem['nota'],
  paradas: [{ ...parada(1, 'Coleta'), situacao: 'Concluída', chegada, saida: chegada }, parada(2, 'Coleta', segunda), parada(3, 'Entrega')],
});

test('para a outra coleta da mesma cidade ele vai sem documento novo', async () => {
  await abrir(carregou({}, null));
  expect(await botao('Cheguei')).toBeTruthy();
  for (const name of ['Iniciar trajeto', 'Montar a Nota']) expect(screen.queryByRole('button', { name })).toBeNull();
  expect(screen.queryByText(/Não saia ainda/)).toBeNull();
});

test('para a coleta em outra cidade ele só segue com os documentos do que já carregou', async () => {
  await abrir(carregou(anapolis, { situacao: 'Rascunho', autorizada: false, nome: 'N1' }));
  expect(await screen.findByText(/Não saia ainda/)).toBeTruthy();
  for (const name of ['Cheguei', 'Iniciar trajeto']) expect(screen.queryByRole('button', { name })).toBeNull();
});

test('com os documentos ele segue, e o que carrega depois sem sinal volta a esperar', () => {
  const v = carregou(anapolis, { situacao: 'Autorizada', autorizada: true });
  const registro = { relogio: 0, corrido: 0, execucao: 'a' };
  const feito = (tipo: string) => ({ metodo: 'rota.frete.viagem.registrar', corpo: { viagem: 'V1', parada: 'P2', tipo }, registro });
  const andou = comPendentes(v, [{ metodo: 'rota.frete.viagem.iniciar_trajeto', corpo: { viagem: 'V1' }, registro }] as any);
  expect(andou.situacao).toBe('Em trânsito');
  const depois = comPendentes(andou, [feito('Chegada'), feito('Saída')] as any);
  expect([depois.situacao, depois.nota?.autorizada]).toEqual(['Carregado', false]);
});

test('com mais de uma Nota, cada uma abre a tela dela', async () => {
  const nota = (nome: string, entregas: string[], situacao: string) => ({ nome, entregas, situacao, autorizada: situacao === 'Autorizada' });
  await abrir(carregou(anapolis, { situacao: 'Rascunho', autorizada: false, nome: 'N2', notas: [nota('N1', ['Goiânia/GO → Campinas/SP'], 'Autorizada'), nota('N2', ['Brasília/DF → Uberlândia/MG'], 'Rascunho')] }));
  expect(await screen.findByText('Nota 2, de Brasília/DF → Uberlândia/MG: Rascunho.')).toBeTruthy();
  expect(screen.getByText('Abrir a Nota 1')).toBeTruthy();
  expect(screen.getByText('Abrir a Nota 2')).toBeTruthy();
});

// --- o desenho da Viagem (#127) ---
test('parado, as Paradas aparecem na ordem da Viagem, com a hora de cada uma e a de agora em palavra', async () => {
  await abrir(carregou({ ...anapolis, situacao: 'Chegou', chegada: { ...chegada, hora: '2026-12-30 11:00:00' } }, null, 'Na coleta'));
  expect(await screen.findByText('Agora. Coleta. Chegou em 30/12/2026 11:00.')).toBeTruthy(); // a placa dela vem primeiro; na lista, é a segunda
  expect(screen.getAllByText(/^(Agora\. )?(Coleta|Entrega)\. /).map((t) => t.props.children)).toEqual([
    'Coleta. Concluída, saída em 30/12/2026 09:00.', 'Agora. Coleta. Chegou em 30/12/2026 11:00.', 'Entrega. Até 30/12/2026 18:00.',
  ]);
  expect(screen.getByRole('link', { name: 'Cancelar o Frete' })).toBeTruthy();
});

test('as setas de trocar de placa mostram o caractere, que o aparelho desenha', async () => {
  await abrir(naColeta);
  expect(await botao('Próxima placa')).toHaveTextContent('›');
  expect(await botao('Placa anterior')).toHaveTextContent('‹');
});

/** O caminhão a 72 km/h, a uns 2,2 km da coleta. `mover` dá a posição seguinte. */
const naEstrada = (latitude = -16.7) => {
  let ver = (_: unknown) => {};
  const mover = async (lat: number, speed = 20) => act(async () => ver({ coords: { latitude: lat, longitude: -49.26, accuracy: 10, speed } }));
  navegador({ ...posicao({ latitude, speed: 20 }), watchPosition: (ok: (p: unknown) => void) => ((ver = ok), 1), clearWatch: () => {} }, { query: async () => ({ state: 'granted' }) });
  return mover;
};
const doDia = (hora: string) => `${new Date().toLocaleDateString('sv')} ${hora}`;

test('andando, o lugar fica em letra grande, e a hora e a distância em linhas curtas, sem a data de hoje', async () => {
  const mover = naEstrada();
  await abrir({ ...viagem, paradas: [parada(1, 'Coleta', { janela_fim: doDia('18:00:00') }), parada(2, 'Entrega')] });
  await botao('Cheguei');
  await mover(-16.7);
  const lugar = screen.getByRole('heading', { name: 'Goiânia/GO' });
  expect(lugar.props['aria-level']).toBe(2);
  expect(StyleSheet.flatten(lugar.props.style).fontSize).toBe(34);
  for (const linha of ['Coleta até 18:00.', 'Faltam 2,2 km em linha reta.']) expect(StyleSheet.flatten(screen.getByText(linha).props.style).fontSize).toBeLessThanOrEqual(20);
});

test('andando, somem o título, a situação, o registro recusado e o caminhão dividido; o pedágio digitado fica', async () => {
  const mover = naEstrada();
  await guardar('r1', { metodo: 'rota.frete.viagem.registrar', registro: { relogio: 1, corrido: 1, execucao: 'a' }, corpo: { viagem: 'V1' } });
  const cargas = ['F1', 'F2'].map((frete) => ({ frete, rota: `Rota do ${frete}`, valor: 3000, peso_kg: 9000, pedagio: 0 }));
  respostas = { registrar: { recusa: 'A foto chegou diferente.' }, ver: { frete: 'F1', aberta: true, situacao: 'Contratado', pedagio: 0, soma: 6000, piso: 4000, km: 800, aviso: null, cargas, paradas: [] } };
  await abrir({ ...viagem, situacao: 'Atribuída', dividida: { aberta: true, mais_uma: true, com_duas: true, gera_o_ciot: false } });
  await fireEvent.changeText(await screen.findByLabelText('Pedágio da viagem inteira (R$)'), '150,50');
  await botao('Apagar o registro recusado');
  await mover(-16.7);
  expect(screen.getAllByRole('button').map((b) => b.props.accessibilityLabel ?? b.props['aria-label'])).toEqual(['Ouvir esta placa']);
  expect(screen.queryAllByRole('link')).toEqual([]);
  for (const some of [viagem.rota, /^Atribuída\./, /foi recusado/, 'Cargas deste caminhão']) expect(screen.queryByText(some)).toBeNull();
  await mover(-16.7, 0);
  expect(screen.getByLabelText('Pedágio da viagem inteira (R$)').props.value).toBe('150,50');
  expect(screen.getByText(viagem.rota)).toBeTruthy();
});

test('a voz não cala quando o caminhão sai do lugar nem quando a distância muda; a próxima fala é a de agora', async () => {
  const mover = naEstrada();
  await abrir(viagem);
  await fireEvent.press(await botao('Ouvir esta placa'));
  await waitFor(() => expect(mockVoz.speak).toHaveBeenCalledTimes(1));
  mockVoz.falando = true;
  mockVoz.stop.mockClear();
  await mover(-16.7);
  await mover(-16.71);
  expect(screen.getByText(/Faltam 3,3 km/)).toBeTruthy();
  expect(mockVoz.stop).not.toHaveBeenCalled();
  mockVoz.falando = false;
  await act(async () => mockVoz.speak.mock.calls[0][1].onDone());
  await mover(-16.72);
  await fireEvent.press(await botao('Ouvir esta placa'));
  await waitFor(() => expect(mockVoz.speak).toHaveBeenCalledTimes(2));
  expect(mockVoz.speak.mock.calls[1][0]).toMatch(/^Goiânia, Goiás\. Coleta até .*Faltam 4,4 quilômetros em linha reta\. Placa 1 de 2\.$/);
});

test('parado, a placa da vez tem título de nível 2', async () => {
  await abrir(naColeta);
  expect((await screen.findByRole('heading', { name: 'Coleta em Goiânia/GO' })).props['aria-level']).toBe(2);
});

// O Aviso vermelho é um alerta; o de pendência, um aviso que o leitor de tela lê sem interromper.
test.each([
  ['falta o CIOT', { ...viagem, situacao: 'Atribuída', faltam: ['CIOT'] }, /Falta o CIOT deste Frete/],
  ['a Nota espera', carregado(null, { faltam: ['Vale-Pedágio'] }), /Não saia ainda/],
  ['o MDF-e ficou aberto', { ...naEntrega({ canhoto, situacao: 'Concluída', saida: chegada }), situacao: 'Entregue', nota: { ...autorizada, mdfe_aberto: true } }, /toque em Descarreguei/],
  ['o MDF-e ficou aberto, para a Empresa', { ...naEntrega({ canhoto, situacao: 'Concluída', saida: chegada }), dirijo: false, situacao: 'Entregue', nota: { ...autorizada, mdfe_aberto: true } }, /toque em Descarreguei/],
])('pendência não é vermelha: %s', async (_, v, texto) => {
  await abrir(v as Viagem, '/frete/viagem?f=F1');
  expect(await screen.findByText(texto)).toBeTruthy();
  expect(screen.queryAllByRole('alert')).toEqual([]);
});

test('o registro guardado sem sinal é aviso, e a Viagem parada continua vermelha', async () => {
  await abrir(viagem);
  await botao('Cheguei');
  comSinal = false;
  await segurar('Cheguei');
  await fireEvent.press(await botao('Tirar a foto e registrar'));
  expect((await screen.findAllByText(/está guardado neste aparelho/)).length).toBeTruthy();
  expect(screen.queryAllByRole('alert')).toEqual([]);
  await screen.unmount();
  comSinal = true;
  await apagarTudo();
  await abrir({ ...viagem, situacao: 'Interrompida' });
  expect(await screen.findByRole('alert')).toHaveTextContent(/parada por uma Ocorrência/);
});

test.each([
  ['antes de carregar', { ...viagem, dirijo: false }, 'A Nota sai depois de o caminhão carregar.'],
  ['depois de carregar', carregado(null, { dirijo: false }), 'A Nota ainda não foi montada.'],
  ['na estrada', carregado(null, { dirijo: false, situacao: 'Em trânsito' }), 'A Nota ainda não foi montada.'],
  ['cancelada', { ...viagem, dirijo: false, situacao: 'Cancelada' }, undefined],
])('sem Nota, a Empresa lê o que vale agora: %s', async (_, v, texto) => {
  await abrir(v, '/frete/viagem?f=F1');
  expect(await screen.findByText(viagem.rota)).toBeTruthy();
  expect(screen.queryAllByText(/^A Nota /).map((t) => t.props.children)).toEqual(texto ? [texto] : []);
  if (!texto) expect(screen.queryByText('Documentos')).toBeNull();
});

test('andando não sobra nenhum link na tela', async () => {
  navegador({ ...posicao({ speed: 20 }), watchPosition: (ok: (p: unknown) => void) => (ok({ coords: { latitude: -16.68, longitude: -49.26, accuracy: 10, speed: 20 } }), 1), clearWatch: () => {} }, { query: async () => ({ state: 'granted' }) });
  await abrir(viagem);
  expect(await screen.findByText(/Não use o app dirigindo/)).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
});

test('sem Viagem marcada, a tela leva ao Mural', async () => {
  await abrir(null);
  expect(await screen.findByText('Você não tem Viagem marcada')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Ver Cargas no Mural' })).toBeTruthy();
});

test('ao sair para a coleta vai de onde o caminhão partiu', async () => {
  navegador(posicao({}));
  respostas.sair = { agora, viagem };
  await abrir({ ...viagem, situacao: 'Atribuída' });
  expect(await screen.findByText(/A Empresa vê os km, não o lugar/)).toBeTruthy();
  await segurar('Sair para a coleta');
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'sair')?.corpo).toEqual({ viagem: 'V1', posicao: { latitude: -16.68, longitude: -49.26, precisao: 10, simulada: false } }));
  expect(await botao('Cheguei')).toBeTruthy();
});

test('parado, o navegador não dá posição nova: ao sair vale a que a tela já segue', async () => {
  const geo = { getCurrentPosition: () => {}, watchPosition: (ok: (p: unknown) => void) => (ok({ coords: { latitude: -16.68, longitude: -49.26, accuracy: 10, speed: 0 } }), 1), clearWatch: () => {} };
  navegador(geo, { query: async () => ({ state: 'granted' }) });
  respostas.sair = { agora, viagem };
  await abrir({ ...viagem, situacao: 'Atribuída' });
  await segurar('Sair para a coleta');
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'sair')?.corpo).toEqual({ viagem: 'V1', posicao: { latitude: -16.68, longitude: -49.26, precisao: 10, simulada: false } }));
});

test.each([[29, -16.68], [31, -16.9]])('a posição que a tela seguia há %i segundos: a velha não vale, e o app lê outra ao sair', async (segundos, latitude) => {
  const geo = { ...posicao({ latitude: -16.9 }), watchPosition: (ok: (p: unknown) => void) => (ok({ coords: { latitude: -16.68, longitude: -49.26, accuracy: 10, speed: 0 } }), 1), clearWatch: () => {} };
  navegador(geo, { query: async () => ({ state: 'granted' }) });
  respostas.sair = { agora, viagem };
  await abrir({ ...viagem, situacao: 'Atribuída' });
  const sair = await botao('Sair para a coleta');
  const depois = Date.now() + segundos * 1000; // o celular dormiu: os timers param, o relógio não
  const relogio = jest.spyOn(Date, 'now').mockImplementation(() => depois);
  try {
    await fireEvent(sair, 'accessibilityAction', { nativeEvent: { actionName: 'activate' } }); // sem o temporizador falso, que desfaz o relógio de cima
    await waitFor(() => expect(chamadas.find((c) => c.metodo === 'sair')?.corpo).toMatchObject({ posicao: { latitude } }));
  } finally {
    relogio.mockRestore();
  }
});

test.each([['Anápolis', { municipio: 'Anápolis', uf: 'GO' }], ['', {}]])('sem a localização a tela pergunta a cidade uma vez, e ele sai do mesmo jeito (%s)', async (cidade, vai) => {
  navegador({ getCurrentPosition: (_: unknown, nao: (e: unknown) => void) => nao({ code: 1 }) });
  respostas.sair = { agora, viagem };
  await abrir({ ...viagem, situacao: 'Atribuída' });
  await segurar('Sair para a coleta');
  const campo = await screen.findByLabelText(/^Cidade de onde você está saindo/);
  expect(chamadas.find((c) => c.metodo === 'sair')).toBeUndefined();
  if (cidade) await fireEvent.changeText(campo, cidade);
  await segurar('Sair para a coleta');
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'sair')?.corpo).toEqual({ viagem: 'V1', ...vai }));
  expect(await botao('Cheguei')).toBeTruthy();
});

test('o telefone de um Frete não fica na tela do outro', async () => {
  await abrir({ ...viagem, carga: 'C1', dirijo: false, contratado: { nome: 'João' } } as unknown as Viagem);
  respostas.ver = { contatos: [{ quem: 'Caminhoneiro', nome: 'João do F1', telefone: '61999990000' }], falta_o_meu: false };
  await fireEvent.press(await screen.findByRole('button', { name: 'Ver o telefone para combinar' }));
  expect(await screen.findByText('Caminhoneiro: João do F1')).toBeTruthy();
  respostas.abrir = { agora, viagem: { ...viagem, name: 'V2', frete: 'F2', carga: 'C2', dirijo: false, contratado: { nome: 'Zé' } } };
  await act(async () => router.navigate('/frete/viagem?f=F2'));
  await waitFor(() => expect(screen.queryByText('Caminhoneiro: João do F1')).toBeNull());
});

test('com a tela ocupada, segurar não faz nada', async () => {
  const acao = jest.fn();
  await render(<Segurar texto="Cheguei" ajuda="Segure por 1 segundo para tirar a foto" ocupado acao={acao} />);
  await segurar('Cheguei');
  await fireEvent(await botao('Cheguei'), 'accessibilityAction', { nativeEvent: { actionName: 'activate' } });
  expect(acao).not.toHaveBeenCalled();
});
