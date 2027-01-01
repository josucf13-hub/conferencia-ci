// A localização no trajeto (#103), no app instalado: opcional, só entre o Liberado da primeira coleta e o Cheguei da
// última entrega. Um serviço com aviso visível entrega a posição mesmo com a tela apagada; daqui sai um ponto a cada 15
// minutos ou 5 km, cifrado no aparelho até o servidor confirmar (rota.frete.localizacao).
//
// Sem a permissão "o tempo todo": o serviço começa com o app aberto, a pedido de quem dirige, e continua. Se o celular
// reiniciar ou o iPhone fechar o app, volta quando a Viagem for aberta de novo.
import * as Location from 'expo-location';
import * as TaskManager from 'expo-task-manager';
import { PermissionsAndroid, Platform } from 'react-native';

import { chamar } from './api';
import { vigia } from './cifrado';
import { TEXTO, TEXTO_DO_EMPREGADO } from './localizacao-texto';
import type { Ponto } from './ponto';
import { marca, type Marca } from './rascunho';
import { guardar, listar, remover } from './rascunho-guardado';
import { logado, novoId, SO_NOTA } from './servidor.native';
import { lerCopia, metros, type Posicao, type Viagem } from './viagem';

const TAREFA = 'localizacao-no-trajeto';
const GUARDADO = 'localizacao'; // o id na loja dos rascunhos; `copia` o deixa fora da conta do que espera o sinal
const CADA = 15 * 60_000;
const LONGE = 5000; // metros
const LOTE = 200; // o limite do servidor
const NEGADA = 'O aparelho não deixou ver a localização. Você pode usar o app normalmente sem ela. Para compartilhar, libere a localização nos ajustes do aparelho e toque de novo.';

type Guardada = Posicao & { id_local: string; registro: Marca; ancora?: Marca & { servidor: string } };
type Estado = { copia: true; ligada: boolean; texto?: string; viagem?: string; ancora?: Guardada['ancora']; ultimo?: Ponto & { em: number }; pontos: Guardada[] };
const VAZIO: Estado = { copia: true, ligada: false, pontos: [] };
const soAEscolha = (e: Estado): Estado => ({ ...VAZIO, ligada: e.ligada, texto: e.texto });

export const TEM = !SO_NOTA; // no app da Nota (#126) nada liga

// Lido uma vez do disco e mantido aqui: no iPhone, com a tela acesa, chega uma posição por segundo.
let estado: Promise<Estado> | undefined;
let mesmaPessoa = vigia(); // o aceite e os pontos de uma não valem para a próxima que entra com o app aberto
function ler() {
  if (!mesmaPessoa()) {
    estado = undefined;
    mesmaPessoa = vigia();
  }
  estado ??= listar().then((itens) => (itens.find((r) => r.id === GUARDADO)?.corpo as Estado | undefined) ?? VAZIO);
  estado.catch(() => (estado = undefined)); // cofre fechado, antes do primeiro desbloqueio: tenta na próxima
  return estado;
}

// Uma mudança por vez: o ponto que chega e o lote que sai mexem no mesmo guardado.
let vez: Promise<unknown> = Promise.resolve();
function mudar(como: (e: Estado) => Estado) {
  const minha = vez.then(async () => {
    const antes = await ler();
    const novo = como(antes);
    if (novo === antes) return;
    if (novo.ligada || novo.pontos.length) await guardar(GUARDADO, novo);
    else await remover(GUARDADO);
    estado = Promise.resolve(novo);
  });
  vez = minha.catch(() => {});
  return minha;
}

async function parar() {
  if (!TEM) return; // o módulo nativo não está no app da Nota (#126)
  if (await Location.hasStartedLocationUpdatesAsync(TAREFA)) await Location.stopLocationUpdatesAsync(TAREFA);
}

/** Aceitou uma explicação que já mudou (#108): nada é coletado até a pessoa aceitar a de agora. */
const antiga = (e: Estado, empregado = false) => e.ligada && e.texto !== TEXTO_DO_EMPREGADO && (empregado || e.texto !== TEXTO);
export const mudouOTexto = async (empregado = false) => antiga(await ler(), empregado);

/** Se a pessoa escolheu compartilhar, com a explicação de agora, e o aparelho ainda deixa. */
export const ligada = async () => (await ler()).ligada && !(await mudouOTexto()) && (await Location.getForegroundPermissionsAsync()).granted;

/** Depois da explicação na tela: pede ao sistema e guarda a escolha. Quem liga o serviço é `acertar`, na janela. */
export async function ligar(empregado: boolean) {
  if (!TEM) return;
  if (!(await Location.requestForegroundPermissionsAsync()).granted) throw new Error(NEGADA);
  // Sem o aviso o serviço funciona e aparece só no gerenciador do Android: a resposta não impede.
  if (Platform.OS === 'android' && Number(Platform.Version) >= 33) await PermissionsAndroid.request('android.permission.POST_NOTIFICATIONS');
  await mudar((e) => ({ ...e, ligada: true, texto: empregado ? TEXTO_DO_EMPREGADO : TEXTO }));
}

/** Para na hora e apaga o que ainda não tinha saído do aparelho. Também ao excluir a conta. */
export async function desligar() {
  await parar();
  await mudar(() => VAZIO);
}

/** Liga ou desliga o serviço conforme a Viagem que a tela acabou de ler. `corrente`: é a de agora, e não a de um Frete antigo. */
export async function acertar(v: Viagem | null, corrente: boolean) {
  const e = await ler();
  if (antiga(e)) return parar();
  if (!e.ligada || (v && !v.dirijo) || (!corrente && v?.name !== e.viagem)) return;
  const outra = v?.dividida?.outro; // na Carga dividida (#117) o caminhão é um só: os pontos valem para as duas, por qualquer uma delas
  const aberta = !!v && (!!outra?.no_trajeto || (!['Entregue', 'Cancelada'].includes(v.situacao) && !!v.paradas.find((p) => p.tipo === 'Coleta')?.saida && !v.paradas.at(-1)!.chegada));
  if (!aberta) {
    await parar();
    await mudar((a) => (a.pontos.length ? a : soAEscolha(a)));
  } else {
    const ancora = (await lerCopia())?.ancora;
    await mudar((a) => (a.viagem === v.name || (!!a.viagem && a.viagem === outra?.viagem) ? { ...a, viagem: v.name, ancora } : { ...soAEscolha(a), viagem: v.name, ancora }));
    if ((await ligada()) && !(await Location.hasStartedLocationUpdatesAsync(TAREFA)))
      await Location.startLocationUpdatesAsync(TAREFA, {
        accuracy: Location.Accuracy.High,
        // O sistema só sabe exigir tempo E distância juntos. Aqui chega uma por minuto, e `anotar` escolhe por tempo OU distância.
        timeInterval: 60_000,
        distanceInterval: 0,
        deferredUpdatesInterval: 60_000,
        activityType: Location.ActivityType.AutomotiveNavigation,
        pausesUpdatesAutomatically: false,
        showsBackgroundLocationIndicator: true,
        foregroundService: {
          notificationTitle: 'Compartilhando a localização',
          notificationBody: 'A Empresa do Frete pode ver onde a carga está até você registrar Cheguei na última entrega. Para parar, abra Localização no trajeto no app.',
        },
      });
  }
  void enviarPontos();
}

async function anotar(posicoes: Location.LocationObject[]) {
  if (!(await logado())) return desligar(); // a sessão terminou neste aparelho
  const guardado = await ler();
  if (!guardado.ligada || antiga(guardado) || !guardado.viagem) return parar();
  await mudar((e) => {
    const agora = marca();
    const emOrdem = [...posicoes].sort((a, b) => a.timestamp - b.timestamp);
    const novos: Guardada[] = [];
    let ultimo = e.ultimo;
    for (const { coords: c, timestamp, mocked } of emOrdem) {
      const idade = emOrdem.at(-1)!.timestamp - timestamp; // o lote chega junto: cada posição tem a sua hora
      const em = agora.relogio - idade;
      if (ultimo && Math.abs(em - ultimo.em) < CADA && metros(ultimo, c) < LONGE) continue;
      ultimo = { latitude: c.latitude, longitude: c.longitude, em };
      novos.push({
        id_local: novoId(), latitude: c.latitude, longitude: c.longitude, precisao: c.accuracy ?? 99_999, simulada: !!mocked,
        registro: { ...agora, relogio: em, corrido: agora.corrido - idade }, ancora: e.ancora,
      });
    }
    return novos.length ? { ...e, ultimo, pontos: [...e.pontos, ...novos] } : e;
  });
  await enviarPontos();
}

if (TEM) TaskManager.defineTask<{ locations: Location.LocationObject[] }>(TAREFA, async ({ data, error }) => {
  if (!error && data?.locations?.length) await anotar(data.locations).catch(() => {});
});

let enviando: Promise<void> | undefined;
/** Manda o que está guardado. Sem sinal ou com recusa, fica para a próxima; só sai daqui o que o servidor confirmou. */
export const enviarPontos = () =>
  (enviando ??= enviarTudo()
    .catch(() => {})
    .finally(() => {
      enviando = undefined;
    }));

async function enviarTudo() {
  for (;;) {
    const { pontos, viagem } = await ler();
    const lote = pontos.slice(0, LOTE);
    if (!lote.length || !(await logado())) return;
    const { continua, aceitar } = await chamar('rota.frete.localizacao.enviar', { viagem, pontos: lote, envio: marca() });
    if (aceitar) { // a explicação que vale para ele é outra: nada mais é coletado até ele ler e concordar
      await parar();
      return void (await mudar((e) => ({ ...VAZIO, ligada: e.ligada })));
    }
    const foram = new Set(lote.map((p) => p.id_local));
    await mudar((e) => {
      const faltam = e.pontos.filter((p) => !foram.has(p.id_local));
      return continua || faltam.length || e.viagem !== viagem ? { ...e, pontos: faltam } : soAEscolha(e);
    });
    if (!continua && (await ler()).viagem === undefined) await parar();
  }
}
