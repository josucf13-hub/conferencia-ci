// A Viagem na tela (#100). A API é rota.frete.viagem: abrir, sair, registrar e foto.
import * as Crypto from 'expo-crypto';

import { chamar } from './api';
import { acertarDacte, esquecerDacte, querDacte } from './dacte-guardado';
import { quando, type Dividida, type Parado, type Repasse } from './frete';
import { doRegistro, marca, pendentes, semSinal, type Marca, type Ocorrido, type Recusaram, type RegistroGuardado } from './rascunho';
import { guardar, listar, remover } from './rascunho-guardado';
import { novoId } from './servidor';
import type { DeTeste } from './de-teste';

export type Registro = {
  name?: string; // sem nome, ainda está só neste aparelho
  hora: string;
  offline?: number;
  recebido_em?: string;
  distancia_m?: number | null;
  contestavel?: number;
  motivos?: string | null;
  recebedor_nome?: string | null;
  recebedor_cpf?: string | null; // só os 3 primeiros números
  ressalva?: string | null;
};
/** A Estadia (#105): "Contando" com o caminhão na Parada; depois do Liberado, a que o servidor gravou. */
export type Estadia = {
  name?: string; situacao: string; valor: number; horas: number; capacidade_kg: number; valor_tonelada_hora: number; carencia_horas: number; desconto_horas: number;
  conta_desde?: string; contestavel?: number; motivos?: string | null; contestar_ate?: string | null; pode_contestar?: boolean; contestacao?: string | null;
  nota?: { situacao: string; nota?: string; motivo?: string | null; emitir_ate?: string | null } | null; // a só dela (#106); quem contratou só vê a situação
  contestacao_da_capacidade?: string | null; documentos?: number; pode_mandar_documento?: boolean; decidir_ate?: string | null; resposta?: string | null;
};
export type ParadaDaViagem = {
  parada: string; ordem: number; tipo: 'Coleta' | 'Entrega'; situacao: string; cep: string; municipio: string; uf: string; endereco: string;
  latitude?: number | null; longitude?: number | null; janela_inicio: string; janela_fim: string; chegada?: Registro | null; saida?: Registro | null;
  previsao?: string | null; atrasada?: boolean; // só para a Empresa (#103)
  // O comprovante da entrega (#102): a foto do canhoto ou a confirmação do Recebedor. E o convite a ele; o e-mail só a Empresa vê.
  canhoto?: Registro | null; confirmacao?: Registro | null;
  capacidade?: (Parado & { contestacao?: string | null; saiu: boolean; pode_contestar: boolean }) | null;
  sem_comprovante?: boolean; // uma Ocorrência nesta entrega conta por que ninguém assinou (#109)
  recusa?: { recusaram: Recusaram; situacao: string; destino?: string | null; responder_ate?: string | null; falta?: string | null } | null; // a carga recusada aqui (#111)
  estadia?: Estadia | null; // sem ela, não passou das horas livres ou quem olha não vê valor
  recebedor?: { razao_social: string; tem_email: boolean; enviado_em?: string | null; usado: boolean; pode_reenviar: boolean; email?: string | null } | null;
};
/** Com várias coletas ou entregas, a Viagem pode ter mais de uma Nota, todas com o mesmo CIOT (#115). */
export type NotaDaViagem = { nome: string; situacao: string; autorizada: boolean; motivo?: string | null; mdfe_aberto?: boolean; entregas: string[] };
export type Viagem = {
  name: string; frete: string; carga: string; situacao: string; rota: string; faltam: string[]; dirijo: boolean; contratante_nome: string; teste?: DeTeste;
  // Quem só dirige (#112) não recebe o cadastro de quem leva, e da Nota só sabe se já pode seguir.
  // As Ocorrências abertas (#109); sem `name`, ainda está só neste aparelho.
  ocorrencias?: { name?: string; tipo: string; parada?: string | null; hora: string }[];
  so_dirijo?: boolean; atribuo?: boolean; empresa?: boolean; condutor?: string | null; contratado: { nome: string } | null; placas: string; paradas: ParadaDaViagem[];
  // A Nota do Frete (#101): o nome, que abre a Nota, só vem para quem emite.
  nota?: { situacao?: string; autorizada: boolean; nome?: string; motivo?: string | null; mdfe_aberto?: boolean; vez?: string | null; falta?: string | null; dacte?: string; notas?: NotaDaViagem[] } | null; // `dacte`: o que o Motorista pode mostrar na fiscalização
  aberturas?: { name: string; nome: string; hora: string; offline: number; relogio_alterado: number }[] | null; // só para o dono do caminhão
  repasse?: Repasse | null; // #114
  dividida?: Dividida | null; // #117
};
export type Posicao = { latitude: number; longitude: number; precisao: number; simulada: boolean };
type Resposta = { agora: string; viagem: Viagem | null };
type Copia = { copia: true; viagem: Viagem; ancora: Marca & { servidor: string } };

const COPIA = 'viagem'; // o id da cópia na loja dos rascunhos

/** A Viagem do servidor, guardada para abrir sem sinal; sem ele, a cópia. Por cima, os registros que ainda não subiram. */
export async function abrirViagem(frete?: string): Promise<Viagem | null> {
  let viagem: Viagem | null, daCopia = false;
  try {
    viagem = await receber(await chamar('rota.frete.viagem.abrir', { frete }), !frete);
  } catch (erro) {
    const copia = await lerCopia();
    const { status = 0 } = erro as { status?: number };
    const semServidor = semSinal(erro) || status === 429 || status >= 500; // não foi recusa: a cópia vale
    // O servidor recusou a Viagem da cópia: ela foi para outra pessoa (#112), e o aparelho esquece.
    if (!semServidor && copia && (!frete || copia.viagem.frete === frete)) {
      await remover(COPIA).catch(() => {});
      await esquecerDacte();
    }
    if (!semServidor || !copia || (frete && copia.viagem.frete !== frete)) throw erro;
    viagem = copia.viagem;
    daCopia = true;
  }
  // O "seguiu viagem" só conta antes do servidor sem sinal: com a Viagem lida dele agora, quem diz que o caminhão pode andar é ele (#110).
  const guardados = (await pendentes().catch(() => [])).flatMap((r) => doRegistro(r) ?? []).filter((r) => daCopia || r.metodo !== 'rota.frete.ocorrencia.retomar');
  const vista = viagem && comPendentes(viagem, guardados);
  if (vista?.dirijo && vista.situacao === 'Entregue') await esquecerDacte(); // também quando a entrega ainda não subiu
  return vista;
}

/** Em qualquer tela: baixa o DACTE que acabou de sair e apaga a cópia de quem não dirige mais a Viagem. */
export const conferirDacte = async () => void ((await querDacte((await lerCopia())?.viagem)) && (await abrirViagem()));

/** Guarda a cópia e a âncora: a hora do servidor junto com a do aparelho, de onde sai a hora do registro sem sinal. */
export async function receber({ agora, viagem }: Resposta, aDeAgora = false) {
  const copia: Copia | undefined = viagem?.dirijo ? { copia: true, viagem, ancora: { ...marca(), servidor: agora } } : undefined;
  if (copia) await guardar(COPIA, copia).catch(() => {});
  else if (aDeAgora) await remover(COPIA).catch(() => {});
  await acertarDacte(viagem, aDeAgora);
  return viagem;
}

export const lerCopia = async () => (await listar().catch(() => [])).find((r) => r.id === COPIA)?.corpo as Copia | undefined;

/** O registro, guardado cifrado no aparelho antes de qualquer envio. */
export async function guardarRegistro(viagem: Viagem, parada: ParadaDaViagem, foto: string, registro: Marca, posicao: Posicao | null, quem?: { nome: string; cpf_inicio: string }) {
  const copia = await lerCopia();
  const guardado: RegistroGuardado = {
    metodo: 'rota.frete.viagem.registrar',
    registro,
    ancora: copia?.ancora,
    corpo: { viagem: viagem.name, parada: parada.parada, tipo: proximo(parada), foto, foto_hash: await sha256(foto), posicao, ...quem },
  };
  await guardar(novoId(), guardado);
}

/** "Iniciar trajeto" também fica no aparelho: sem sinal na estrada, a chegada à entrega depende dele. */
export async function guardarTrajeto(viagem: Viagem) {
  const guardado: RegistroGuardado = { metodo: 'rota.frete.viagem.iniciar_trajeto', registro: marca(), ancora: (await lerCopia())?.ancora, corpo: { viagem: viagem.name } };
  await guardar(novoId(), guardado);
}

/** O Motorista abriu o DACTE: vai com a hora do aparelho, como os registros da Parada. */
export async function guardarAbertura(viagem: Viagem) {
  const guardado: RegistroGuardado = { metodo: 'rota.frete.fiscalizacao.abriu', registro: marca(), ancora: (await lerCopia())?.ancora, corpo: { viagem: viagem.name } };
  await guardar(novoId(), guardado);
}

/** A Ocorrência e o "seguiu viagem" de quem dirige também esperam o sinal, na ordem (#109). */
export async function guardarOcorrencia(corpo: Omit<Ocorrido, 'foto_hash'>, registro: Marca) {
  const foto_hash = corpo.foto && (await sha256(corpo.foto));
  await guardar(novoId(), { metodo: 'rota.frete.ocorrencia.abrir', registro, ancora: (await lerCopia())?.ancora, corpo: { ...corpo, foto_hash } } satisfies RegistroGuardado);
}
export async function guardarRetomada(viagem: string) {
  await guardar(novoId(), { metodo: 'rota.frete.ocorrencia.retomar', registro: marca(), ancora: (await lerCopia())?.ancora, corpo: { viagem } } satisfies RegistroGuardado);
}

/** O que acontece na estrada (docs/fluxos.md, jornada 9), e o que para a Viagem de quem já saiu da coleta. */
export const TIPOS_DE_OCORRENCIA = ['Avaria', 'Falta', 'Recusa', 'Acidente', 'Roubo ou furto', 'Pane', 'Atraso', 'Outro'];
export const PARAM = ['Acidente', 'Roubo ou furto', 'Pane'];
export const paraAViagem = (v: Viagem, tipo: string) => PARAM.includes(tipo) && ['Em trânsito', 'Na entrega'].includes(v.situacao);

export async function sha256(base64: string) {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  const resumo = await Crypto.digest(Crypto.CryptoDigestAlgorithm.SHA256, bytes);
  return Array.from(new Uint8Array(resumo), (b) => b.toString(16).padStart(2, '0')).join('');
}

/** A Parada da vez: a primeira que ainda não terminou. */
export const daVez = (v: Viagem) => v.paradas.find((p) => p.situacao === 'Pendente' || p.situacao === 'Chegou');
/** A vez é de outra coleta na cidade em que o caminhão já está (#115): ele vai sem documento novo. */
export function naMesmaCidade(v: Viagem) {
  const p = daVez(v);
  const antes = v.paradas.filter((x) => x.situacao === 'Concluída').at(-1);
  return v.situacao === 'Carregado' && p?.tipo === 'Coleta' && !!antes && p.uf === antes.uf && p.municipio.toLowerCase() === antes.municipio.toLowerCase();
}
/** O próximo registro da Parada: na entrega, o Liberado espera o comprovante. */
export const proximo = (p: ParadaDaViagem): 'Chegada' | 'Saída' | 'Canhoto' =>
  p.situacao !== 'Chegou' ? 'Chegada' : p.tipo === 'Entrega' && !p.canhoto && !p.confirmacao && !p.sem_comprovante ? 'Canhoto' : 'Saída';

/** Por que o Liberado ainda não sai com a carga recusada (#111). Quem confere é o servidor. */
export function esperaODestino(p: ParadaDaViagem) {
  const r = p.recusa;
  if (!r || p.situacao !== 'Chegou') return undefined;
  const assinou = !!(p.canhoto || p.confirmacao);
  if (r.situacao === 'Com destino') return r.falta ?? undefined;
  if (r.recusaram === 'Total') return assinou ? undefined : 'Espere aqui: a carga recusada ainda não tem destino, e a espera continua contando. Se quem recebe mudar de ideia, comprove a entrega.';
  return assinou ? 'Espere aqui: a parte recusada ainda não tem destino, e a espera continua contando.' : 'Comprove a parte que foi recebida. A parte recusada ainda espera um destino.';
}

/** A Viagem como a pessoa a deixou, com o que ainda não chegou ao servidor. */
export function comPendentes(viagem: Viagem, guardados: RegistroGuardado[]): Viagem {
  return guardados.reduce((v, { metodo, corpo, registro }) => {
    if (metodo === 'rota.frete.pagamento.marcar' || metodo === 'rota.frete.fiscalizacao.abriu') return v;
    if (metodo === 'rota.frete.viagem.iniciar_trajeto') return corpo.viagem === v.name && podeSeguir(v) ? { ...v, situacao: 'Em trânsito' } : v;
    if (metodo === 'rota.frete.ocorrencia.retomar') return corpo.viagem === v.name && v.situacao === 'Interrompida' ? { ...v, situacao: v.paradas.some((p) => p.situacao === 'Chegou') ? 'Na entrega' : 'Em trânsito' } : v;
    if (metodo === 'rota.frete.ocorrencia.abrir') {
      if (corpo.viagem !== v.name) return v;
      const nova = { tipo: corpo.tipo, parada: corpo.parada, hora: noFormatoDoServidor(new Date(registro.relogio)) };
      const semComprovante = (p: ParadaDaViagem) => p.parada === corpo.parada && p.tipo === 'Entrega' && p.situacao === 'Chegou' && corpo.tipo !== 'Recusa';
      return {
        ...v, situacao: paraAViagem(v, corpo.tipo) ? 'Interrompida' : v.situacao, ocorrencias: [...(v.ocorrencias ?? []), nova],
        paradas: v.paradas.map((p) =>
          semComprovante(p) ? { ...p, sem_comprovante: true }
          : corpo.recusaram && p.parada === corpo.parada ? { ...p, recusa: { recusaram: corpo.recusaram, situacao: 'Com a Empresa' } } : p),
      };
    }
    const parada = daVez(v);
    if (corpo.viagem !== v.name || parada?.parada !== corpo.parada || proximo(parada) !== corpo.tipo || (corpo.tipo === 'Saída' && esperaODestino(parada))) return v;
    const hora = noFormatoDoServidor(new Date(registro.relogio));
    if (corpo.tipo === 'Canhoto') return { ...v, paradas: v.paradas.map((p) => (p === parada ? { ...p, canhoto: { hora, recebedor_nome: corpo.nome, recebedor_cpf: corpo.cpf_inicio } } : p)) };
    const nova: ParadaDaViagem = {
      ...parada,
      situacao: corpo.tipo === 'Chegada' ? 'Chegou' : 'Concluída',
      [corpo.tipo === 'Chegada' ? 'chegada' : 'saida']: { hora },
    };
    const paradas = v.paradas.map((p) => (p === parada ? nova : p));
    const onde = parada.tipo.toLowerCase();
    const situacao = corpo.tipo === 'Chegada' ? `Na ${onde}` : !paradas.some((p) => p.situacao === 'Pendente') ? 'Entregue' : parada.tipo === 'Coleta' ? 'Carregado' : 'Em trânsito';
    const carregou = corpo.tipo === 'Saída' && parada.tipo === 'Coleta'; // o que entrou agora ainda não tem documento (#115)
    return { ...v, situacao, paradas, ...(carregou && v.nota ? { nota: { ...v.nota, autorizada: false } } : {}) };
  }, viagem);
}

const dois = (n: number) => String(n).padStart(2, '0');
const noFormatoDoServidor = (d: Date) => `${d.getFullYear()}-${dois(d.getMonth() + 1)}-${dois(d.getDate())} ${dois(d.getHours())}:${dois(d.getMinutes())}:00`;

// Acima disto o caminhão está andando: nenhum botão além do Ouvir, e o registro é recusado.
export const PAROU = 'A Viagem está parada por uma Ocorrência. Abra a Ocorrência para dizer que o caminhão seguiu ou para ver o que a Empresa escolheu.';
export const ANDANDO = 10 / 3.6; // 10 km/h em metros por segundo

/** Metros em linha reta, só para mostrar. A distância do registro quem calcula é o servidor. */
export function metros(a: { latitude: number; longitude: number }, b: { latitude: number; longitude: number }) {
  const rad = Math.PI / 180;
  const leste = (b.longitude - a.longitude) * rad * Math.cos(((a.latitude + b.latitude) / 2) * rad);
  return Math.hypot((b.latitude - a.latitude) * rad, leste) * 6_371_000;
}
export const distancia = (m: number) => (m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(m < 10_000 ? 1 : 0).replace('.', ',')} km`);

/** O que a placa da Parada diz, na tela e no Ouvir: em frases curtas. Andando cabe em 120 caracteres (docs/telas.md). */
export function falaDaParada(v: Viagem, p: ParadaDaViagem, longe?: number) {
  const chegou = p.situacao === 'Chegou';
  if (!chegou && p.situacao !== 'Pendente') return `${p.tipo} em ${p.municipio}/${p.uf}. ${p.situacao}.`;
  return [
    `${p.tipo} em ${p.municipio}/${p.uf}.`,
    chegou ? `Chegada às ${p.chegada ? quando(p.chegada.hora).slice(-5) : ''}.` : `Até ${quando(p.janela_fim)}.`,
    !chegou && longe !== undefined && (longe < 100 ? 'Você está no local.' : `Faltam ${distancia(longe)} em linha reta.`),
  ].filter(Boolean).join(' ');
}

/** Carregado e com os documentos autorizados: o trajeto pode começar. Quem confere é o servidor. */
// Sem `carga` é um Frete externo (#107): o que falta só avisa.
export const podeSeguir = (v: Viagem) => v.situacao === 'Carregado' && (!v.carga || (!!v.nota?.autorizada && !v.faltam.length));

/** No repasse (#114): de quem é a vez de emitir, e o quê. */
export const daVezDeQuem = (v: Viagem) => (v.nota?.vez === 'Sua vez' ? `Sua vez: falta ${v.nota.falta}. ${v.nota.falta?.startsWith('o encerramento') ? 'Abra a Nota e toque em Encerrar.' : 'Abra a Nota, confira e toque em Emitir.'}` : v.nota?.vez ? `${v.nota.vez}: falta ${v.nota.falta}. O app avisa quando sair.` : '');

/** O que falta para sair, para carregar ou para seguir com a carga. */
export function falta(v: Viagem, p: ParadaDaViagem) {
  if (!v.carga) {
    if (p.recusa) return esperaODestino(p) && 'Diga na Ocorrência onde a carga recusada vai ficar.';
    const itens = [...v.faltam, ...(v.situacao === 'Carregado' && !v.nota?.autorizada ? ['CT-e e MDF-e autorizados pelo app'] : [])];
    return itens.length ? `Frete externo. O app só avisa: falta ${itens.join(' e ')}. Rode com os documentos da viagem.` : undefined;
  }
  if (v.situacao === 'Carregado') {
    if (podeSeguir(v) || naMesmaCidade(v)) return undefined;
    if (v.nota?.vez && !v.faltam.length) return `Não saia ainda. ${daVezDeQuem(v)}`;
    if (v.faltam.length) return `Não saia ainda: falta ${v.faltam.join(' e ')}. A Nota só fica pronta quando a Empresa informar.`;
    const estado = v.so_dirijo ? 'Quem emite é quem tem o caminhão. O app avisa por e-mail quando sair.' : !v.nota ? 'A Nota ainda não foi montada.' : v.nota.situacao === 'Cancelada' ? 'A Nota foi cancelada.' : v.nota.situacao === 'Emitindo' ? 'A SEFAZ ainda não respondeu.' : 'Abra a Nota, confira e toque em Emitir.';
    return `Não saia ainda: aguardando documentos. ${estado}`;
  }
  if (p.tipo !== 'Coleta') return esperaODestino(p);
  if (v.faltam.includes('CIOT')) return 'Falta o CIOT deste Frete. Sem ele o caminhão não sai para a coleta.';
  if (!v.faltam.includes('Vale-Pedágio')) return undefined;
  return p.situacao === 'Chegou'
    ? 'Não carregue ainda: falta o Vale-Pedágio. A Empresa é avisada assim que a sua chegada entra no sistema.'
    : 'Falta o Vale-Pedágio. A Empresa precisa informar antes de carregar.';
}

/** Quem recebeu e a ressalva, no canhoto e na confirmação. */
export const falaDoComprovante = (r: Registro) =>
  `Recebido por ${r.recebedor_nome}${r.recebedor_cpf ? `, CPF que começa com ${r.recebedor_cpf}` : ''}. ${r.ressalva ? `Ressalva: ${r.ressalva}` : ''}`.trim();

/** Um registro em uma frase, para os dois lados. */
export function falaDoRegistro(r: Registro) {
  if (!r.name) return `${quando(r.hora)}, guardado neste aparelho. Vai quando o sinal voltar.`;
  const local = r.distancia_m == null ? '' : `, a ${distancia(r.distancia_m)} do local`;
  const chegou = r.offline ? ` Offline: feito sem sinal e recebido em ${quando(r.recebido_em!)}.` : '';
  return `${quando(r.hora)}${local}.${chegou} ${r.contestavel ? `Pode ser contestado: ${r.motivos!.toLowerCase()}.` : 'Vale sempre: foto e GPS dentro do raio.'}`;
}
