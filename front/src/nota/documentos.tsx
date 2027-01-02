// Os documentos da Nota no desenho aprovado: os dois cartões (CT-e, do frete; MDF-e, da viagem) com o estado de cada
// um, e a linha do tempo com o que a SEFAZ já registrou. Só mostra o que `ler` devolve (documentos e eventos).
import { useRef } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Icone } from '../icone';
import type { NomeIcone } from '../icones';
import { dataHora, type Passo } from '../pecas';
import { anima, atraso, cor, letra } from '../tema';
import { autorizador, daCidade, estadoDa, foraDoAr, parou, type Documento, type Nota } from './comum';

// O grupo do MDF-e é a UF de descarga, ou UF/etapa na emissão por coleta (#57); o do CT-e é o número da entrega.
export const doEstado = (d: Documento) => (!d.grupo ? d.tipo : d.tipo === 'CT-e' ? `CT-e da entrega ${d.grupo}` : `${d.tipo} de ${d.grupo.split('/')[0]}`);
/** "CT-e 2 (entrega 1)" e "MDF-e 2 (MG)": o número da entrega não encosta no do documento. */
export const comNumero = (d: Documento) => `${d.tipo} ${d.numero}${!d.grupo ? '' : d.tipo === 'CT-e' ? ` (entrega ${d.grupo})` : ` (${d.grupo.split('/')[0]})`}`;

type Estado = 'A emitir' | 'Autorizado' | 'Enviando' | 'Esperando' | 'Recusado' | 'Falta' | 'Encerrado' | 'Cancelado' | 'Da transportadora';
// Palavra, ícone e cor (a regra dos três sinais).
const ESTADO: Record<Estado, [NomeIcone, string, string]> = {
  'A emitir': ['circle-dashed', cor.tinta2, cor.placa2],
  Autorizado: ['circle-check', cor.ok, cor.okFundo],
  Enviando: ['send', cor.info, cor.infoFundo],
  Esperando: ['hourglass', cor.tinta2, cor.placa2],
  Recusado: ['octagon-alert', cor.erro, cor.erroFundo],
  Falta: ['circle-dashed', cor.tinta2, cor.placa2],
  Encerrado: ['flag', cor.ok, cor.okFundo],
  Cancelado: ['ban', cor.tinta2, cor.placa2],
  'Da transportadora': ['truck', cor.tinta2, cor.placa2],
};
// Com mais de um do mesmo tipo (#57), o cartão mostra o que mais pede atenção.
const DO_SERVIDOR: [string, Estado][] = [
  ['Rejeitado', 'Recusado'], ['Enviado', 'Enviando'], ['Reservado', 'Enviando'], ['Autorizado', 'Autorizado'], ['Encerrado', 'Encerrado'], ['Cancelado', 'Cancelado'],
];

function estadoDoTipo(nota: Nota, tipo: string): Estado {
  const docs = nota.documentos.filter((d) => d.tipo === tipo);
  const achado = DO_SERVIDOR.find(([situacao]) => docs.some((d) => d.situacao === situacao));
  const indo = nota.situacao === 'Emitindo' && !foraDoAr(nota) && !parou(nota);
  if (achado?.[1] === 'Recusado' && indo && !nota.evento_pedido) return 'Enviando'; // a recusa é da tentativa anterior
  if (achado && !(achado[1] === 'Enviando' && !indo)) return achado[1];
  const { situacao, mdfeEDela, esperando } = estadoDa(nota);
  if (tipo === 'MDF-e' && mdfeEDela) return 'Da transportadora';
  if (situacao === 'Emitindo' || esperando) return 'Esperando';
  return 'Falta';
}

function Cartao({ nome, sub, estado, chegou, ordem }: { nome: string; sub: string; estado: Estado; chegou?: boolean; ordem: number }) {
  const [icone, tinta, fundo] = ESTADO[estado];
  const primeiro = useRef(estado).current;
  const bate = chegou || primeiro !== estado; // mudou com a tela aberta; a Nota antiga já abre carimbada
  return (
    <View style={e.cartao}>
      <View style={[e.folha, estado === 'Enviando' && anima.viaja]}>
        <View style={e.linha}>
          <Text style={e.nome}>{nome}</Text>
          <View style={e.barras}>
            {BARRAS.map((largura, i) => (
              <View key={i} style={{ width: largura, backgroundColor: PRETO }} />
            ))}
          </View>
        </View>
        <Text style={e.sub}>{sub}</Text>
        <View style={e.caixa}>
          <View style={e.divisoria} />
        </View>
        {estado === 'Enviando' ? <View style={[e.luz, anima.luz]} /> : null}
        {estado === 'Autorizado' ? (
          <View style={e.carimbo}>
            <View style={[e.tinta, bate && [anima.carimbo, atraso(160 + ordem * 200)]]}>
              <Icone nome="check" tamanho={23} cor={TINTA} />
            </View>
          </View>
        ) : null}
      </View>
      <View style={[e.pe, { backgroundColor: fundo }]}>
        <Icone nome={icone} tamanho={20} cor={tinta} />
        <Text style={[e.estado, { color: tinta }]}>{estado}</Text>
      </View>
    </View>
  );
}

const SUB: Record<string, string> = { 'CT-e': 'do frete', 'MDF-e': 'da viagem', 'NFS-e': 'do frete' };
/** Os cartões de uma lista de documentos, com o estado de cada um. Para o leitor de tela, uma frase só. */
export function Cartoes({ docs, chegou }: { docs: [tipo: string, estado: Estado, quantos?: number][]; chegou?: boolean }) {
  const fala = docs.map(([tipo, estado, quantos]) => `${quantos && quantos > 1 ? `${quantos} ` : ''}${tipo}, ${SUB[tipo]}: ${estado}.`).join(' ');
  return (
    <View role="img" aria-label={fala} style={e.par}>
      {docs.map(([tipo, estado, quantos], i) => (
        <Cartao key={tipo} ordem={i} chegou={chegou} nome={quantos && quantos > 1 ? `${quantos} ${tipo}` : tipo} sub={SUB[tipo]} estado={estado} />
      ))}
    </View>
  );
}

/** Os cartões da Nota emitida: a NFS-e dentro da cidade, ou o CT-e e o MDF-e. `chegou`: a SEFAZ acabou de autorizar. */
export function DocumentosDaNota({ nota, chegou }: { nota: Nota; chegou?: boolean }) {
  const tipos = nota.documentos.some((d) => d.tipo === 'NFS-e') ? ['NFS-e'] : nota.so_estadia ? ['CT-e'] : ['CT-e', 'MDF-e'];
  return (
    <Cartoes
      chegou={chegou}
      docs={tipos.map((tipo) => [
        tipo,
        estadoDoTipo(nota, tipo),
        // Quantos valem: os MDF-e já encerrados das coletas anteriores não contam com o aberto.
        nota.documentos.filter((d) => d.tipo === tipo && DO_SERVIDOR.find(([s]) => s === d.situacao)?.[1] === estadoDoTipo(nota, tipo)).length,
      ])}
    />
  );
}

// Os eventos da SEFAZ e, na NFS-e, da Sefin Nacional (rota/emissor/eventos.py): o tipo é o código do leiaute.
const EVENTO: Record<string, (doc: string) => string> = {
  '110111': (doc) => `${doc} cancelado`,
  '101101': (doc) => `${doc} cancelada`,
  '110112': (doc) => `${doc} encerrado`,
  '110114': (doc) => `Motorista incluído no ${doc}`,
  '110110': (doc) => `Carta de correção do ${doc}`,
  '110190': (doc) => `Entrega que não deu certo, registrada no ${doc}`,
  '110191': (doc) => `Registro da entrega cancelado no ${doc}`,
};

/** Quem entrou no MDF-e depois de emitir. Com um MDF-e por estado, a mesma pessoa entra em cada um e aparece uma vez. */
export const condutoresIncluidos = (nota: Nota) =>
  (nota.eventos ?? []).filter((ev, i, todos) => ev.condutor && ev.registrado_em && todos.findIndex((x) => x.condutor === ev.condutor) === i)
    .map((ev) => ({ titulo: `Condutor incluído: ${ev.condutor}`, quando: ev.registrado_em! }));

/** O que já aconteceu, na ordem em que a SEFAZ registrou, e o que falta. */
export function passosDa(nota: Nota): Passo[] {
  const { situacao, esperando } = estadoDa(nota);
  const nfse = daCidade(nota);
  const feitos = [
    ...nota.documentos.filter((d) => d.autorizado_em).map((d) => ({ quando: d.autorizado_em!, titulo: `${doEstado(d)} ${d.tipo === 'NFS-e' ? 'autorizada' : 'autorizado'}`, desfez: false })),
    ...(nota.eventos ?? []).filter((ev) => ev.registrado_em).map((ev) => {
      const doc = nota.documentos.find((d) => d.chave && d.chave === ev.chave);
      const nome = doc ? doEstado(doc) : 'documento';
      return { quando: ev.registrado_em!, titulo: ev.condutor ? `Condutor incluído no ${nome}: ${ev.condutor}` : EVENTO[ev.tipo_evento]?.(nome) ?? `${ev.descricao ?? 'Evento'} (${nome})`, desfez: ['110111', '101101', '110191'].includes(ev.tipo_evento) };
    }),
  ].sort((a, b) => a.quando.localeCompare(b.quando));
  const passos: Passo[] = feitos.map((f) => ({ titulo: f.titulo, sub: dataHora(f.quando), estado: 'feito', desfez: f.desfez }));
  if (situacao === 'Emitindo') {
    if (foraDoAr(nota) || parou(nota)) passos.push({ titulo: parou(nota) ? 'A emissão parou no meio' : `${autorizador(nota)} não respondeu`, sub: 'O app tenta de novo sozinho.', estado: 'agora' }, { titulo: 'Autorização', sub: 'Sem ela, não saia com a carga.', estado: 'depois' });
    else passos.push({ titulo: `Esperando a resposta ${nfse ? 'do Emissor Nacional' : 'da SEFAZ'}`, sub: 'Costuma levar menos de um minuto.', estado: 'agora' });
  } else if (esperando) {
    passos.push({ titulo: 'Averbação da seguradora', estado: 'agora' }, { titulo: 'MDF-e autorizado', estado: 'depois' });
  } else if (situacao === 'Autorizada' && nota.proxima_coleta) {
    passos.push({ titulo: `Coleta em ${nota.proxima_coleta}`, estado: 'agora' }, { titulo: 'Encerrar o MDF-e ao descarregar', estado: 'depois' });
  } else if (situacao === 'Autorizada' && nota.documentos.some((d) => d.tipo === 'MDF-e')) { // CT-e complementar, substituto e estadia não têm MDF-e
    passos.push({ titulo: 'Encerrar o MDF-e ao descarregar', estado: 'depois' });
  }
  return passos;
}

// O papel impresso é claro de dia e de noite, como no protótipo: a folha não segue o tema.
const PAPEL = '#FBFAF5', PRETO = '#16201B', TINTA = '#0B6B43';
const BARRAS = [2, 1, 3, 1, 2, 1, 1, 3, 2, 1, 2, 3, 1, 1, 2, 1, 3, 1, 2, 2, 1, 3];
const e = StyleSheet.create({
  par: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, maxWidth: 460 },
  // Na tela de 320, um embaixo do outro: lado a lado, "Autorizado" e "MDF-e" se partiam no meio.
  cartao: { flexGrow: 1, flexShrink: 1, flexBasis: 150, minWidth: 0, borderRadius: 16, overflow: 'hidden', backgroundColor: cor.placa2 },
  folha: { margin: 12, padding: 12, borderRadius: 2, backgroundColor: PAPEL, gap: 2, overflow: 'hidden' },
  linha: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  nome: { fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: 21, lineHeight: 26, color: PRETO },
  barras: { flex: 1, minWidth: 0, height: 26, flexDirection: 'row', gap: 2, overflow: 'hidden' },
  sub: { fontFamily: letra.texto, fontSize: 16, lineHeight: 22, color: PRETO },
  caixa: { height: 18, marginTop: 8, borderWidth: 1, borderColor: PRETO },
  divisoria: { position: 'absolute', left: '58%', top: 0, bottom: 0, width: 1, backgroundColor: PRETO },
  luz: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  carimbo: { position: 'absolute', right: 8, bottom: 6, transform: [{ rotate: '-10deg' }] },
  tinta: { width: 38, height: 38, borderRadius: 19, borderWidth: 3, borderColor: TINTA, backgroundColor: 'rgba(251,250,245,.86)', alignItems: 'center', justifyContent: 'center' },
  pe: { flexDirection: 'row', alignItems: 'center', gap: 7, paddingVertical: 10, paddingHorizontal: 12 },
  estado: { flex: 1, minWidth: 0, fontFamily: letra.texto, fontSize: 16, lineHeight: 20, fontWeight: '700' },
});
