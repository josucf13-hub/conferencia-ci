import { TEXTO } from '../../src/localizacao-texto';
import type { Viagem } from '../../src/viagem';
import { celular, servidor, type Pedido } from './celular';

// A localização no trajeto (#103) no app instalado: quando liga, o que guarda, o que manda e quando apaga.
type Posicao = { coords: { latitude: number; longitude: number; accuracy: number }; timestamp: number; mocked?: boolean };
type Tarefa = (corpo: { data?: { locations: Posicao[] }; error: null }) => Promise<void>;
const mockGps = { deixa: true, ligado: false, tarefa: undefined as Tarefa | undefined, opcoes: undefined as any };
jest.mock('expo-location', () => ({
  Accuracy: { High: 4 },
  ActivityType: { AutomotiveNavigation: 2 },
  requestForegroundPermissionsAsync: async () => ({ granted: mockGps.deixa }),
  getForegroundPermissionsAsync: async () => ({ granted: mockGps.deixa }),
  hasStartedLocationUpdatesAsync: async () => mockGps.ligado,
  startLocationUpdatesAsync: async (_nome: string, opcoes: unknown) => void Object.assign(mockGps, { ligado: true, opcoes }),
  stopLocationUpdatesAsync: async () => void (mockGps.ligado = false),
}));
jest.mock('expo-task-manager', () => ({ defineTask: (_nome: string, tarefa: Tarefa) => (mockGps.tarefa = tarefa) }));

const abrir = () => ({
  ...(require('../../src/localizacao') as typeof import('../../src/localizacao')),
  ...(require('../../src/rascunho-guardado') as typeof import('../../src/rascunho-guardado')),
  receber: (require('../../src/viagem') as typeof import('../../src/viagem')).receber,
});
const parada = (tipo: string, mais = {}) => ({ parada: tipo, tipo, situacao: 'Pendente', chegada: null, saida: null, ...mais });
const viagem = (mais = {}) =>
  ({ name: 'V1', situacao: 'Em trânsito', dirijo: true, paradas: [parada('Coleta', { chegada: {}, saida: {} }), parada('Entrega')], ...mais }) as unknown as Viagem;
const noLocal = (latitude: number, timestamp: number): Posicao => ({ coords: { latitude, longitude: -49, accuracy: 12 }, timestamp });
const chega = (...locations: Posicao[]) => mockGps.tarefa!({ data: { locations }, error: null });
const MINUTO = 60_000;
const INICIO = new Date('2026-12-25T12:00:00Z').getTime();

let pedidos: Pedido[] = [];
let responder: () => { json: unknown } | Error;
const enviados = () => pedidos.filter((p) => p.url.includes('localizacao.enviar')).map((p) => JSON.parse(p.corpo));
const guardado = async (app: ReturnType<typeof abrir>) => (await app.listar()).find((r) => r.id === 'localizacao')?.corpo as any;

beforeEach(() => {
  jest.resetModules();
  jest.useFakeTimers({ now: INICIO, doNotFake: ['setImmediate', 'nextTick', 'queueMicrotask', 'setTimeout'] });
  Object.assign(mockGps, { deixa: true, ligado: false, tarefa: undefined, opcoes: undefined });
  celular.cofre.set('sessao', JSON.stringify({ acesso: 'a', renovacao: 'r', vence: INICIO + 1000 * MINUTO }));
  responder = () => ({ json: { message: { recebidos: 1, continua: true } } });
});
afterEach(() => jest.useRealTimers());

const noTrajeto = async () => {
  const app = abrir();
  pedidos = servidor(() => responder());
  await app.ligar(false);
  await app.receber({ agora: '2026-12-25 09:00:00', viagem: viagem() });
  await app.acertar(viagem(), true);
  return app;
};

it('só liga para quem escolheu, entre o Liberado da primeira coleta e o Cheguei da última entrega', async () => {
  const app = abrir();
  await app.acertar(viagem(), true);
  expect(mockGps.ligado).toBe(false); // não escolheu

  await app.ligar(false);
  await app.acertar(viagem({ paradas: [parada('Coleta', { chegada: {} }), parada('Entrega')] }), true);
  expect(mockGps.ligado).toBe(false); // ainda na coleta

  await app.acertar(viagem(), true);
  expect(mockGps.ligado).toBe(true);
  expect(mockGps.opcoes.foregroundService.notificationTitle).toBe('Compartilhando a localização');

  await app.acertar(viagem({ name: 'ANTIGA', situacao: 'Entregue' }), false); // olhou um Frete antigo
  expect(mockGps.ligado).toBe(true);
  await app.acertar(viagem({ paradas: [parada('Coleta', { saida: {} }), parada('Entrega', { chegada: {} })] }), true);
  expect(mockGps.ligado).toBe(false);
});

it('quem aceitou a explicação antiga não compartilha nada até aceitar a de agora (#108)', async () => {
  const app = abrir();
  pedidos = servidor(() => responder());
  await app.guardar('localizacao', { copia: true, ligada: true, viagem: 'V1', pontos: [] }); // como a versão anterior do app gravava
  mockGps.ligado = true; // o serviço ainda de pé, de antes da atualização
  expect([await app.ligada(), await app.mudouOTexto()]).toEqual([false, true]);
  await chega(noLocal(-16, INICIO)); // a posição que chega já não entra, e o serviço para
  expect([mockGps.ligado, enviados(), (await guardado(app)).pontos]).toEqual([false, [], []]);
  await app.acertar(viagem(), true); // abrir a Viagem não religa
  expect(mockGps.ligado).toBe(false);

  await app.ligar(false);
  await app.acertar(viagem(), true);
  expect([await app.mudouOTexto(), mockGps.ligado]).toEqual([false, true]);
  await chega(noLocal(-16, INICIO));
  expect(enviados()).toHaveLength(1);
  responder = () => ({ json: { message: { recebidos: 1, continua: false } } });
  await chega(noLocal(-17, INICIO)); // a Viagem acabou: a escolha e a versão ficam para a próxima
  expect((await guardado(app)).viagem).toBeUndefined();
  expect(await app.mudouOTexto()).toBe(false);
});

it('quem nega no sistema continua sem compartilhar, e a mensagem diz que o app funciona', async () => {
  const app = abrir();
  mockGps.deixa = false;
  await expect(app.ligar(false)).rejects.toThrow(/usar o app normalmente/);
  await app.acertar(viagem(), true);
  expect([await app.ligada(), mockGps.ligado]).toEqual([false, false]);
});

it('manda um ponto a cada 15 minutos ou 5 km, com a hora de cada um', async () => {
  await noTrajeto();
  await chega(noLocal(-16, INICIO));
  jest.setSystemTime(INICIO + 5 * MINUTO);
  await chega(noLocal(-16.01, INICIO + 5 * MINUTO)); // 1 km em 5 minutos: não conta
  expect(enviados()).toHaveLength(1);
  jest.setSystemTime(INICIO + 16 * MINUTO);
  // O sistema juntou duas: a de 6 minutos atrás já passou de 5 km; a de agora está perto dela.
  await chega(noLocal(-16.07, INICIO + 16 * MINUTO), noLocal(-16.06, INICIO + 10 * MINUTO));
  jest.setSystemTime(INICIO + 26 * MINUTO);
  await chega(noLocal(-16.07, INICIO + 26 * MINUTO)); // parado, 16 minutos depois do último

  const pontos = enviados().flatMap((e) => e.pontos);
  expect(pontos.map((p) => [p.latitude, (p.registro.relogio - INICIO) / MINUTO])).toEqual([[-16, 0], [-16.06, 10], [-16.07, 26]]);
  expect(pontos[0]).toMatchObject({ precisao: 12, simulada: false, ancora: { servidor: '2026-12-25 09:00:00' } });
  expect(enviados()[0].viagem).toBe('V1');
});

it('sem sinal guarda cifrado, sobrevive ao app fechado e manda depois, uma vez só', async () => {
  await noTrajeto();
  responder = () => new Error('fetch failed');
  await chega(noLocal(-16, INICIO));
  jest.setSystemTime(INICIO + 20 * MINUTO);
  await chega(noLocal(-16.2, INICIO + 20 * MINUTO));
  expect([...celular.arquivos.values()].map((b) => Buffer.from(b).toString('latin1')).join()).not.toContain('latitude');

  jest.resetModules(); // o Android fechou o app
  const app = abrir();
  pedidos = servidor(() => responder());
  responder = () => ({ json: { message: { recebidos: 2, continua: true } } });
  await app.enviarPontos();
  await app.enviarPontos();
  expect(enviados().map((e) => e.pontos.length)).toEqual([2]);
  expect((await guardado(app)).pontos).toEqual([]);
});

it('o servidor diz que o trajeto acabou: para e apaga a última posição do aparelho', async () => {
  const app = await noTrajeto();
  responder = () => ({ json: { message: { recebidos: 0, continua: false } } });
  await chega(noLocal(-16, INICIO));
  expect(mockGps.ligado).toBe(false);
  expect(await guardado(app)).toEqual({ copia: true, ligada: true, texto: TEXTO, pontos: [] });
});

it('marcado como empregado depois do aceite: para, e só volta com o texto dele', async () => {
  const app = await noTrajeto();
  expect([await app.mudouOTexto(), await app.mudouOTexto(true)]).toEqual([false, true]);
  responder = () => ({ json: { message: { recebidos: 0, continua: false, aceitar: true } } });
  await chega(noLocal(-16, INICIO));
  expect([mockGps.ligado, await app.mudouOTexto(), (await guardado(app)).pontos]).toEqual([false, true, []]);
  await app.acertar(viagem(), true); // abrir a Viagem não religa
  expect(mockGps.ligado).toBe(false);
  await app.ligar(true);
  expect([await app.mudouOTexto(), await app.mudouOTexto(true)]).toEqual([false, false]);
});

it('desligar no meio para o serviço e apaga o que não saiu', async () => {
  const app = await noTrajeto();
  responder = () => new Error('fetch failed');
  await chega(noLocal(-16, INICIO));
  expect((await guardado(app)).pontos).toHaveLength(1);
  await app.desligar();
  expect([mockGps.ligado, await app.ligada(), await guardado(app)]).toEqual([false, false, undefined]);
  await app.acertar(viagem(), true);
  expect(mockGps.ligado).toBe(false);
});

it('sem sessão neste aparelho, a próxima posição para tudo', async () => {
  const app = await noTrajeto();
  await app.apagarTudo();
  await chega(noLocal(-16, INICIO));
  expect([mockGps.ligado, enviados().length, await guardado(app)]).toEqual([false, 0, undefined]);
});

it('na Carga dividida o serviço segue enquanto a outra Viagem do caminhão está no trajeto (#117)', async () => {
  const app = await noTrajeto();
  const entregue = { situacao: 'Entregue', paradas: [parada('Coleta', { saida: {} }), parada('Entrega', { chegada: {}, saida: {} })] };
  const outro = { frete: 'F2', viagem: 'V2', rota: '', no_trajeto: true };
  await app.acertar(viagem({ ...entregue, dividida: { outro } }), true); // entregou a primeira, e a outra carga segue
  expect(mockGps.ligado).toBe(true);
  responder = () => new Error('fetch failed');
  await chega(noLocal(-16, INICIO));
  await app.acertar(viagem({ name: 'V2', dividida: { outro: { ...outro, frete: 'F1', viagem: 'V1' } } }), true); // abriu a outra: o ponto guardado fica
  expect(await guardado(app)).toMatchObject({ viagem: 'V2', pontos: [{}] });
  await app.acertar(viagem({ ...entregue, dividida: { outro: { ...outro, no_trajeto: false } } }), true);
  expect(mockGps.ligado).toBe(false);
});

it('o aceite de uma pessoa não vale para a próxima que entra no mesmo aparelho', async () => {
  const app = await noTrajeto();
  expect(mockGps.ligado).toBe(true);
  const conta = require('../../src/servidor') as { esquecerSessao: () => Promise<void>; concluirLogin: (c: string, s: string) => Promise<void> };
  await conta.esquecerSessao();
  celular.cofre.set('login', JSON.stringify({ verificador: 'v', state: 's' }));
  pedidos = servidor(({ url }) => ({ json: url.endsWith('get_token') ? { access_token: 'b', refresh_token: 'b', expires_in: 3600 } : { message: { usuario: 'beto' } } }));
  await conta.concluirLogin('codigo', 's'); // com o app aberto o tempo todo
  await chega(noLocal(-16, INICIO));
  expect(await app.ligada()).toBe(false);
  expect(mockGps.ligado).toBe(false);
  expect(enviados()).toEqual([]);
});
