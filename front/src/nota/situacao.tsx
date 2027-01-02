// Em que pé a Nota está: o título da tela, os cartões do CT-e e do MDF-e, a linha do tempo e a resposta da SEFAZ.
import { Children, useEffect, type ReactNode } from 'react';

import { StyleSheet, Text, View } from 'react-native';

import { Botao } from '../componentes';
import { Aviso, botoes, Chamada, Coluna, Dados, dataHora, Duas, e as p, LinhaDoTempo, Placa, real, Recolhido, rotaDa, Texto, Trajeto, useLargo } from '../pecas';
import { TOMADOR } from './campos';
import { autorizador, daCidade, eCorrecao, emLista, estadoDa, foraDoAr, nomesDe, parou, respondeu, type Agir, type Nota } from './comum';
import { condutoresIncluidos, comNumero, DocumentosDaNota, doEstado, passosDa } from './documentos';
import { paraOnde } from './entregas';
import { baixar, PdfsDaNota } from './pdfs';
import { docsComQr } from './qr-da-nota';
import * as br from '../formatos';

// A Nota só da Estadia ou do complemento (#106): não há carga nova para sair.
const estadiaEmDocumento = (nota: Nota) =>
  `${nota.cte_complementado ? 'CT-e complementar autorizado' : 'NFS-e autorizada'}. ${nota.valor_estadia ? 'A Estadia' : 'O complemento do frete'} já está em documento.`;

/** O título da tela e a frase embaixo dele: primeiro o que a pessoa precisa saber para viajar. */
export function chamadaDa(nota: Nota): [titulo: string, sub?: string] {
  const { situacao, mdfeEDela, esperando, editavel } = estadoDa(nota);
  const rota = nota.origem_municipio || nota.destino_municipio ? rotaDa(nota) : 'Criar nota';
  if (foraDoAr(nota)) return [`${autorizador(nota)} está fora do ar`, 'O caminhão espera. Sua Nota está guardada, com tudo o que você conferiu.'];
  if (parou(nota)) return ['A emissão parou no meio', 'Não saia com a carga. Sua Nota está guardada, e a resposta fica nela.'];
  if (eCorrecao(nota) && situacao === 'Autorizada') {
    return nota.cte_substituido ? ['O CT-e substituto saiu', 'Ele vale no lugar do errado. O MDF-e da viagem não muda.'] : ['O CT-e complementar saiu', 'O CT-e e o MDF-e da viagem não mudam.'];
  }
  if (eCorrecao(nota) && editavel && situacao !== 'Rejeitada') return ['Confira a correção', 'Compare com o que você combinou antes de emitir.'];
  if (situacao === 'Emitindo' && nota.evento_pedido === 'Encerrar') return ['Encerrando a viagem', 'Pode fechar o app: a resposta fica nesta Nota.'];
  if (situacao === 'Emitindo' && nota.evento_pedido === 'Cancelar') return ['Cancelando a Nota', 'Ela ainda vale até a SEFAZ responder. Pode fechar o app: a resposta fica nesta Nota.'];
  if (situacao === 'Emitindo') return [daCidade(nota) ? 'Enviando para o Emissor Nacional' : 'Enviando para a SEFAZ', 'Pode fechar o app: a resposta fica nesta Nota.'];
  if (situacao === 'Feita na Nota Fiscal Fácil') return ['Feita na Nota Fiscal Fácil', 'O CT-e, o MDF-e e o QR Code ficam no aplicativo do governo. As chaves estão guardadas aqui.'];
  if (situacao === 'Encerrada') return ['Viagem encerrada', 'O MDF-e foi encerrado. A viagem terminou.'];
  if (situacao === 'Cancelada' && daCidade(nota)) return ['Nota cancelada', 'A NFS-e não vale mais. Se o frete for acontecer, emita outra.'];
  if (situacao === 'Cancelada') return ['Nota cancelada', 'Não viaje com ela. O QR Code e o PDF não valem mais.'];
  if (situacao === 'Rejeitada' && nota.ctes_que_faltam?.length) {
    const das = (grupos: string[]) => `${grupos.length > 1 ? 'das entregas' : 'da entrega'} ${emLista(grupos)}`;
    const prontos = nota.documentos.filter((d) => d.tipo === 'CT-e' && d.situacao === 'Autorizado').map((d) => d.grupo!);
    const guardado = prontos.length > 1 ? `Os CT-e ${das(prontos)} saíram e estão guardados: eles não são reenviados.` : `O CT-e ${das(prontos)} saiu e está guardado: ele não é reenviado.`;
    return respondeu(nota)
      ? [`A SEFAZ recusou o CT-e ${das(nota.ctes_que_faltam)}. Não saia ainda.`, `${guardado} Corrija e emita de novo.`]
      : [`Falta o CT-e ${das(nota.ctes_que_faltam)}. Não saia ainda.`, `${guardado} Veja o motivo e emita de novo.`];
  }
  if (situacao === 'Rejeitada') {
    return daCidade(nota)
      ? ['A NFS-e foi recusada. Não saia ainda.', 'Corrija e emita de novo.']
      : ['A SEFAZ recusou o CT-e. Não saia ainda.', 'Corrija e emita de novo.'];
  }
  if (nota.mdfe_cancelado) return ['O MDF-e foi cancelado', nota.mdfe_cancelado];
  if (situacao === 'Autorizada' && nota.so_estadia) return [estadiaEmDocumento(nota)];
  if (situacao !== 'Só CT-e autorizado') return [rota];
  if (nota.nff) return ['O CT-e saiu. Falta o MDF-e.', 'O MDF-e desta viagem sai na Nota Fiscal Fácil, com os dados desta tela. Sem ele a carga não pode sair.'];
  if (nota.mdfe_dela) return ['O seu CT-e foi autorizado', nota.mdfe_dela === 'guardado' ? 'A sua emissão terminou. O MDF-e da transportadora está guardado nesta Nota.' : 'A sua emissão terminou. Antes de sair, guarde aqui o MDF-e da transportadora.'];
  if (mdfeEDela) return ['O seu CT-e foi autorizado', 'O MDF-e desta viagem é o da transportadora: o app não emite outro.'];
  if (esperando) return ['O CT-e saiu. Falta a averbação.', 'Você ainda não pode sair. O MDF-e só vai quando a seguradora der o número.'];
  if (!respondeu(nota)) return ['O CT-e saiu. Falta o MDF-e.', 'Não saia ainda. Veja o motivo e emita de novo: o CT-e não é reenviado.'];
  return ['A SEFAZ recusou o MDF-e. Não saia ainda.', 'O CT-e foi autorizado e está guardado. Corrija e emita de novo: o CT-e não é reenviado.'];
}

/** O que o Ouvir lê no topo: só onde a pessoa precisa decidir se sai com a carga. */
export function falaDa(nota: Nota): string | undefined {
  const { situacao, semMdfe, esperando } = estadoDa(nota);
  if (situacao !== 'Rejeitada' && !semMdfe && !foraDoAr(nota) && !parou(nota)) return undefined; // pode sair, ou ainda está enviando
  const [titulo, sub] = chamadaDa(nota);
  const motivo = situacao === 'Emitindo' || esperando ? '' : nota.motivo_situacao;
  return [titulo, motivo, sub].filter(Boolean).map((t) => (/[.!?]$/.test(t!) ? t : `${t}.`)).join(' ');
}

const hora = (iso?: string | null) => (iso ? dataHora(iso).split(', ')[1] : '');

/** Logo depois de emitir: pode sair, e o que vem agora. `abrir` mostra a Nota de sempre, com o QR. */
export function PodeSair({ nota, agir, abrir }: { nota: Nota; agir: Agir; abrir: () => void }) {
  const docs = nota.documentos.filter((d) => d.situacao === 'Autorizado');
  const saiu = emLista(docs.filter((d) => d.autorizado_em).map((d) => `${doEstado(d)} às ${hora(d.autorizado_em)}`));
  const numeros = emLista(docs.filter((d) => d.numero).map((d) => comNumero(d)));
  const pdf = docsComQr(nota)[0];
  const titulo = 'Autorizada. O caminhão pode sair.';
  useEffect(() => void globalThis.navigator?.vibrate?.([40, 90, 40]), []); // só o Android tem; nos outros, nada
  return (
    <Duas>
      <Coluna>
        <Placa viva>
          <Chamada viva titulo={titulo.replace('. ', '.\n')} sub={saiu && `${saiu}.`} fala={`${titulo} ${saiu ? `A autorização saiu: ${saiu}.` : ''}`.trim()} />
          <DocumentosDaNota nota={nota} chegou />
          <Texto viva>Nela está o que mostrar na fiscalização.</Texto>
          <Botao e={botoes} viva icone="qr-code" texto="Abrir a Nota" acao={abrir} />
        </Placa>
        <Placa titulo="O que vem agora">
          <LinhaDoTempo
            passos={[
              { titulo: 'Nota autorizada', sub: numeros || undefined, estado: 'feito' },
              ...condutoresIncluidos(nota).map((c) => ({ titulo: c.titulo, sub: hora(c.quando), estado: 'feito' as const })),
              { titulo: nota.destino_municipio ? `Rodar até ${nota.destino_municipio}` : 'Rodar até a entrega', sub: pdf ? 'Mande o PDF para quem contratou você, se ele pediu.' : undefined, estado: 'agora' },
              ...(daCidade(nota) ? [] : [{ titulo: 'Descarregou? Toque em Descarreguei', sub: 'Isso encerra o MDF-e.', estado: 'depois' as const }]),
            ]}
          />
          {pdf ? <Botao e={botoes} secundario icone="share-2" texto="Mandar o PDF" acao={() => baixar(agir, nota.name, pdf.tipo)} /> : null}
        </Placa>
      </Coluna>
      <Coluna estreita>
        <DadosDaNota nota={nota} titulo="Esta Nota" />
      </Coluna>
    </Duas>
  );
}

/** `children`: os botões do que fazer agora, dentro da mesma placa. */
export function Situacao({ nota, agir, emitir, children }: { nota?: Nota; agir: Agir; emitir: () => void; children?: ReactNode }) {
  const largo = useLargo();
  const situacao = nota?.situacao;
  if (!nota || !situacao || ((situacao === 'Rascunho' || situacao === 'Pronta para emitir') && !nota.acoes?.Cancelar?.so_o_ciot)) return null;
  const { esperando, mdfeEDela, meioCancelada, parada: recusada } = estadoDa(nota);
  if (esperando) return null; // a placa da Averbação (emissao.tsx) mostra os cartões e os passos
  const terminou = situacao === 'Encerrada' || situacao === 'Cancelada';
  const resposta = !nota.motivo_situacao || mdfeEDela ? '' : nota.proxima_coleta || !respondeu(nota) ? nota.motivo_situacao : `Resposta ${daCidade(nota) ? 'do Emissor Nacional' : 'da SEFAZ'}: ${nota.motivo_situacao}`;
  // NFS-e autorizada com resposta: o cancelamento não saiu, e o texto diz o que fazer agora (rejeicoes.py).
  const naoCancelou = situacao === 'Autorizada' && daCidade(nota) && Boolean(resposta);
  const passos = passosDa(nota);
  if (situacao !== 'Emitindo' && !nota.documentos.length && !passos.length && !resposta && !Children.toArray(children).length) return null; // feita na NFF: nada a dizer aqui
  return (
    <Placa titulo={situacao === 'Autorizada' ? 'Situação' : undefined}>
      {situacao === 'Autorizada' ? (
        <Aviso tom="ok" texto={nota.so_estadia ? (eCorrecao(nota) ? 'CT-e autorizado.' : 'O documento do frete não muda.') : daCidade(nota) ? 'NFS-e autorizada. O frete dentro da cidade não leva CT-e nem MDF-e.' : 'CT-e e MDF-e autorizados. A viagem pode começar.'} />
      ) : null}
      {recusada && resposta ? <Aviso texto={resposta} /> : null}
      {naoCancelou ? <Aviso texto={`Pedido de cancelamento: ${nota.motivo_situacao}`} /> : null}
      {recusada ? children : null}
      {nota.proxima_coleta ? (
        <>
          <Texto>{resposta}</Texto>
          <Botao e={botoes} texto={`Coletei em ${nota.proxima_coleta}: emitir`} acao={emitir} />
        </>
      ) : null}
      {nota.documentos.length || situacao === 'Emitindo' ? <DocumentosDaNota nota={nota} /> : null}
      {/* Mais de um do mesmo tipo (coletas ou entregas, #57): o cartão resume e a lista diz cada um. */}
      {new Set(nota.documentos.map((d) => d.tipo)).size < nota.documentos.length ? (
        <Dados linhas={nota.documentos.map((d) => [[doEstado(d), d.numero && `número ${d.numero}`].filter(Boolean).join(', '), d.situacao])} />
      ) : null}
      {passos.length && !recusada ? <LinhaDoTempo passos={passos} deitada={largo && passos.length > 1} /> : null}
      {meioCancelada ? <Botao e={botoes} texto="Emitir um MDF-e novo" acao={emitir} /> : null}
      {!recusada && !naoCancelou && resposta && !nota.proxima_coleta ? (
        terminou || situacao === 'Autorizada' ? (
          <Recolhido titulo={`Ver a resposta ${daCidade(nota) ? 'do Emissor Nacional' : 'da SEFAZ'}`}>
            <Texto apoio>{resposta}</Texto>
          </Recolhido>
        ) : (
          <Texto apoio>{resposta}</Texto>
        )
      ) : null}
      <PdfsDaNota nota={nota} agir={agir} />
      {recusada ? null : children}
    </Placa>
  );
}

const juntar = (...partes: (string | number | null | undefined)[]) => partes.filter(Boolean).join(', ');

/** O trecho e os dados da Nota, só com o que ela traz do servidor: sem dado, a linha não aparece. */
export function DadosDaNota({ nota, titulo = 'Dados da Nota', emGrade }: { nota?: Nota; titulo?: string; emGrade?: boolean }) {
  if (!nota) return null;
  const n = nota as Nota & Record<string, string | number | undefined>;
  const [remetente, destinatario] = [nomesDe(nota, 'Remetente')[0], nomesDe(nota, 'Destinatário').at(-1)];
  const papel = n.subcontratacao ? 'Tomador' : TOMADOR[String(n.toma) as keyof typeof TOMADOR];
  const cidade = (municipio: unknown, uf: unknown) => (municipio ? `${municipio}${uf ? ` (${uf})` : ''}` : 'A definir');
  const linhas = (
    [
      ['Valor do frete', Number(n.valor_frete) > 0 ? real(Number(n.valor_frete)) : ''],
      ['Quem paga', emLista([...new Set(nomesDe(nota, papel ?? '').filter(Boolean))])],
      ['Carga', juntar(n.produto, Number(n.peso) > 0 ? br.peso(n.peso!) : '')],
      ...nota.documentos
        .filter((d) => d.numero)
        .map((d) => [doEstado(d), juntar(`Número ${d.numero}`, d.autorizado_em && `às ${dataHora(d.autorizado_em).split(', ')[1]}`)]),
      ...((nota.entregas?.length ?? 0) > 1 ? nota.entregas! : []).map((x, i) => [`Entrega ${i + 1}`, paraOnde(nota, x)]),
      ['Caminhão', nota.placa ? br.placa(nota.placa) : ''],
      ['CIOT', String(n.ciot ?? '')], // o que o app gera (#89) só aparecia no PDF do MDF-e
      ['Motivo do cancelamento', nota.motivo_do_cancelamento ?? ''],
    ] as [string, string][]
  ).filter(([, valor]) => valor);
  const comRota = n.origem_municipio || n.destino_municipio;
  // No computador, os fatos ficam em três colunas, sem placa.
  if (emGrade) {
    const valor = linhas.find(([rotulo]) => rotulo === 'Valor do frete');
    const resto = linhas.filter((l) => l !== valor);
    const fatos: [string, string, string?][] = [
      ['De', remetente || cidade(n.origem_municipio, n.origem_uf), remetente && cidade(n.origem_municipio, n.origem_uf)],
      ['Para', destinatario || cidade(n.destino_municipio, n.destino_uf), destinatario && cidade(n.destino_municipio, n.destino_uf)],
      ...resto,
    ];
    return (
      <View role="group" aria-label={titulo} style={estilos.grade}>
        {valor ? <View style={estilos.linhaInteira}><Text style={p.apoio}>{valor[0]}</Text><Text style={p.valor}>{valor[1]}</Text></View> : null}
        {fatos.map(([rotulo, texto, sub], i) => (
          <View key={`${rotulo}-${i}`} style={estilos.fato}>
            <Text style={p.apoio}>{rotulo}</Text>
            <Text style={p.forte}>{texto}</Text>
            {sub ? <Text style={p.apoio}>{sub}</Text> : null}
          </View>
        ))}
      </View>
    );
  }
  return linhas.length || comRota ? (
    <Placa titulo={titulo}>
      {comRota ? (
        <Trajeto de={{ nome: cidade(n.origem_municipio, n.origem_uf), sub: remetente }} para={{ nome: cidade(n.destino_municipio, n.destino_uf), sub: destinatario }} />
      ) : null}
      <Dados linhas={linhas} />
    </Placa>
  ) : null;
}

const estilos = StyleSheet.create({
  linhaInteira: { width: '100%' }, // o valor em letra grande não cabe num terço
  grade: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 22 },
  fato: { width: '33.33%', minWidth: 180, paddingRight: 24, gap: 2 },
});
