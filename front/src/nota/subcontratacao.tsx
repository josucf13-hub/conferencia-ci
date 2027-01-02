// Subcontratação (#86): quem paga é a transportadora, o CT-e do TAC sai ligado ao dela, e o MDF-e da viagem é de
// quem a gerencia. Aqui ficam a parte do formulário e a placa do MDF-e da transportadora.
import { useState } from 'react';
import { Text, View } from 'react-native';

import { chamar, naFila } from '../api';
import { escolherArquivo } from '../arquivo';
import { verPdf } from '../compartilhar';
import { Botao, Campo, Escolha } from '../componentes';
import { limpar, SIM_NAO } from './campos';
import { CamposDaParte, estadoDa, LerCodigo, Placa, SUB, useEstilos, type Agir, type Nota, type Parte } from './comum';
import type { Formulario } from './formulario';
import * as br from '../formatos';

export const EU_GERENCIO = 'Não, eu gerencio a viagem';
const MDFE_DELA = { Sim: 'Sim, ela já fez', [EU_GERENCIO]: 'Não, e quem gerencia a viagem sou eu', 'Não sei': 'Não sei' };
const AVISO_MDFE: Record<string, string> = {
  Sim: 'Sai só o seu CT-e. O MDF-e da viagem é o dela: guarde nesta nota, pela busca, pelo código de barras ou pelo PDF.',
  [EU_GERENCIO]: 'Saem o seu CT-e e o seu MDF-e. Preencha o CIOT, o pagamento e o seguro como de costume.',
  'Não sei': 'Pergunte à transportadora antes de emitir. Se ela já fez o MDF-e, você não faz outro; se não fez e é você quem gerencia a viagem, saem os dois.',
};
const PDF_COMPLETO = 'O PDF completo do MDF-e da transportadora é o melhor na fiscalização. Peça a ela, se puder; sem ele, o seu CT-e sai do mesmo jeito.';

const arquivo = async (tipos: string[]) => (await escolherArquivo(tipos))?.base64;

/** O CT-e dela, pelos três caminhos. `aoLer`: os dados da transportadora que vieram no XML. */
export function CteDaTransportadora({ f, agir, aoLer }: { f: Formulario; agir: Agir; aoLer?: (tomador: Parte) => void }) {
  const { e } = useEstilos();
  const [camera, setCamera] = useState(false); // lendo o código de barras do CT-e da transportadora

  // O CT-e da transportadora: XML ou PDF (arquivo em base64) ou a chave lida na câmera. Do XML vem ela também.
  const lerCte = (corpo: Record<string, string>) =>
    agir(async () => {
      const lido = await chamar(`${SUB}.ler_cte`, corpo);
      if (lido.erro) throw new Error(lido.erro);
      setCamera(false);
      f.mudar('cte_transportadora')(lido.chave);
      const dela = Object.fromEntries(Object.entries(lido.tomador ?? {}).filter(([, v]) => v)) as Parte;
      f.setTomador((t) => ({ ...t, ...dela }));
      Object.keys(dela).forEach((c) => f.corrigido(`tomador.${c}`));
      aoLer?.(dela);
      f.setLeitura(lido.aviso ?? 'Chave do CT-e da transportadora conferida.');
    });

  return (
    <>
      <Text style={e.texto}>Quem paga é a transportadora. O seu CT-e sai ligado ao dela: sem ele, a nota não emite.</Text>
      <Botao e={e} texto="Enviar o XML ou o PDF do CT-e da transportadora" acao={() => agir(async () => {
        const lido = await arquivo(['text/xml', 'application/xml', 'application/pdf']);
        if (lido) await lerCte({ arquivo: lido });
      })} secundario />
      <LerCodigo texto="Ler o código de barras do CT-e da transportadora" aberto={camera} alternar={() => setCamera(!camera)} modelo="57" aoLer={(c) => lerCte({ chave: c.chave })} />
      <Campo e={e} rotulo="Chave do CT-e da transportadora" formato="chave" valor={f.campos.cte_transportadora} mudar={f.mudar('cte_transportadora')} erro={f.erros.cte_transportadora} />
    </>
  );
}

export function MdfeDaViagem({ f }: { f: Formulario }) {
  const { e, escolha } = useEstilos();
  return (
    <Placa titulo="MDF-e da viagem">
      <Escolha e={escolha} rotulo="A transportadora já fez o MDF-e desta viagem?" opcoes={MDFE_DELA} valor={f.campos.mdfe_transportadora} mudar={f.mudar('mdfe_transportadora')} />
      {f.campos.mdfe_transportadora ? <Text style={e.texto}>{AVISO_MDFE[f.campos.mdfe_transportadora]}</Text> : null}
    </Placa>
  );
}

export function Trajeto({ f }: { f: Formulario }) {
  const { escolha } = useEstilos();
  return (
    <>
      <Placa titulo="O seu trajeto">
        <Escolha e={escolha} rotulo="Você faz o trajeto todo ou só um trecho?" opcoes={{ '0': 'O trajeto todo, do remetente ao destinatário', '1': 'Só um trecho' }} valor={f.campos.trecho ?? '0'} mudar={f.mudar('trecho')} />
        {f.soUmTrecho ? (
          <>
            <Escolha e={escolha} rotulo="Onde você pega a carga?" opcoes={{ nao: 'No remetente', sim: 'Em outro lugar' }} valor={f.expedidor ? 'sim' : 'nao'} mudar={(v) => f.setExpedidor(v === 'sim' ? {} : undefined)} />
            <Escolha e={escolha} rotulo="Onde você entrega a carga?" opcoes={{ nao: 'No destinatário', sim: 'Em outro lugar' }} valor={f.recebedor ? 'sim' : 'nao'} mudar={(v) => f.setRecebedor(v === 'sim' ? {} : undefined)} />
          </>
        ) : null}
      </Placa>
      {f.soUmTrecho && f.expedidor ? <Ponta f={f} titulo="Local onde você pega" parte="expedidor" valor={f.expedidor} setValor={f.setExpedidor} /> : null}
      {f.soUmTrecho && f.recebedor ? <Ponta f={f} titulo="Local onde você entrega" parte="recebedor" valor={f.recebedor} setValor={f.setRecebedor} /> : null}
    </>
  );
}

export function ContratadoPorTransportadora({ f, agir }: { f: Formulario; agir: Agir }) {
  const { escolha } = useEstilos();
  return (
    <>
      <Placa titulo="Contratado por transportadora">
        <Escolha e={escolha} rotulo="Uma transportadora contratou você para este frete?" opcoes={SIM_NAO} valor={f.campos.subcontratacao ?? '0'} mudar={f.mudar('subcontratacao')} />
        {f.subcontratado ? <CteDaTransportadora f={f} agir={agir} /> : null}
      </Placa>
      {f.subcontratado ? (
        <>
          <CamposDaParte f={f} titulo="Transportadora" parte="tomador" valor={f.tomador} setValor={f.setTomador} />
          <Trajeto f={f} />
          <MdfeDaViagem f={f} />
        </>
      ) : null}
    </>
  );
}

/** O repasse pelo app (#114): a chave do CT-e dela chega sozinha, e quem faz o MDF-e já foi combinado. */
export function DoRepasse({ f }: { f: Formulario }) {
  const { e } = useEstilos();
  return (
    <>
      <Placa titulo="Contratado por transportadora">
        <Text style={e.texto}>
          {f.campos.cte_transportadora ? `O CT-e da transportadora já saiu, e a chave dele está nesta nota: ${br.chave(f.campos.cte_transportadora)}.` : 'Aguardando o CT-e da transportadora. A chave dele chega sozinha a esta nota, e o app avisa.'}
        </Text>
        <Text style={e.texto}>{f.campos.mdfe_transportadora === 'Sim' ? 'O MDF-e da viagem é dela. Sai só o seu CT-e.' : 'O MDF-e da viagem é seu. Saem o seu CT-e e o seu MDF-e, com o seguro da transportadora.'}</Text>
      </Placa>
      <CamposDaParte f={f} titulo="Transportadora" parte="tomador" valor={f.tomador} setValor={f.setTomador} />
    </>
  );
}

/** De quem ele pega ou a quem entrega no trecho. Quase sempre é a própria transportadora, então os dados dela vêm com um toque. */
function Ponta({ f, titulo, parte, valor, setValor }: { f: Formulario; titulo: string; parte: string; valor: Parte; setValor: (mudar: (atual?: Parte) => Parte) => void }) {
  const { e } = useEstilos();
  return (
    <>
      <CamposDaParte f={f} titulo={titulo} parte={parte} valor={valor} setValor={(v) => setValor((atual) => (typeof v === 'function' ? v(atual ?? {}) : v))} />
      {f.tomador.documento && valor.documento !== f.tomador.documento ? (
        <Botao e={e} texto={`${titulo}: é a transportadora`} acao={() => setValor(() => limpar(f.tomador))} secundario />
      ) : null}
    </>
  );
}

// O MDF-e da transportadora: busca, código de barras, 44 números ou PDF. Volta a Nota lida.
export function MdfeDaTransportadora({ nota, agir }: { nota?: Nota; agir: Agir }) {
  const { e } = useEstilos();
  const [camera, setCamera] = useState(false);
  const [chave, setChave] = useState('');
  if (!nota || !estadoDa(nota).mdfeEDela || nota.situacao === 'Emitindo') return null;

  const mdfeDela = (metodo: string, corpo: Record<string, string> = {}) =>
    agir(async () => {
      setCamera(false);
      const pedir = metodo === 'buscar_mdfe' ? naFila : chamar; // a busca abre o A1: roda no worker
      const lida = await pedir(`${SUB}.${metodo}`, { nota: nota.name, ...corpo });
      setChave(''); // só depois de guardada: recusada, a pessoa corrige em vez de digitar tudo de novo
      return lida;
    });

  const guardados = nota.mdfes_da_transportadora ?? [];
  const qual = (i: number) => (guardados.length > 1 ? ` ${i + 1}` : '');
  const estados = new Set((nota.entregas ?? []).map((x) => x.descarga_uf)).size;
  const abrir = (m: { name: string; chave?: string | null }, i: number) => (
    <Botao key={m.name} e={e} texto={`Abrir o MDF-e${qual(i)} da transportadora`} acao={() => agir(async () => void (await verPdf(
      `/api/method/${SUB}.baixar_mdfe?nota=${encodeURIComponent(nota.name)}&mdfe=${encodeURIComponent(m.name)}`, 'MDFe-transportadora.pdf', 'application/pdf')))} />
  );
  if (nota.ligada)
    return (
      <Placa titulo="MDF-e da transportadora">
        <Text style={e.texto}>
          {!guardados.length ? 'O MDF-e da viagem é da transportadora. Ele chega sozinho aqui quando ela emitir.'
            : guardados.length > 1 ? 'Os MDF-e da viagem saíram, um por estado de descarga. Mostre todos na fiscalização, junto com o seu CT-e.'
              : 'O MDF-e da viagem saiu. Mostre este na fiscalização, junto com o seu CT-e.'}
        </Text>
        {guardados.map(abrir)}
      </Placa>
    );

  return (
    <Placa titulo="MDF-e da transportadora">
      {guardados.length ? null : <Text style={e.texto}>Guarde aqui o MDF-e que a transportadora fez para esta viagem.</Text>}
      {estados > 1 ? <Text style={e.texto}>{`A carga vai para ${estados} estados: a transportadora faz um MDF-e para cada um. Guarde todos.`}</Text> : null}
      {guardados.map((m, i) => (
        <View key={m.name}>
          <Text style={e.texto}>{m.chave ? `Guardado nesta nota: ${br.chave(m.chave)}.` : 'PDF guardado nesta nota, sem a chave.'}</Text>
          {abrir(m, i)}
          <Botao e={e} texto={`Tirar o MDF-e${qual(i)} da nota`} acao={() => mdfeDela('tirar_mdfe', { mdfe: m.name })} secundario />
        </View>
      ))}
      <Botao e={e} texto="Buscar o MDF-e dela no governo" acao={() => mdfeDela('buscar_mdfe')} secundario />
      <LerCodigo texto="Ler o código de barras do MDF-e" aberto={camera} alternar={() => setCamera(!camera)} modelo="58" aoLer={(c) => mdfeDela('guardar_mdfe', { chave: c.chave })} />
      <Campo e={e} rotulo="Os 44 números da chave do MDF-e" formato="chave" valor={chave} mudar={setChave} />
      <Botao e={e} texto="Guardar a chave" acao={() => mdfeDela('guardar_mdfe', { chave })} secundario />
      <Botao e={e} texto="Anexar o PDF do MDF-e" acao={() => agir(async () => {
        const pdf = await arquivo(['application/pdf']);
        if (pdf) await mdfeDela('guardar_mdfe', { arquivo: pdf });
      })} secundario />
      <Text style={e.texto}>{PDF_COMPLETO}</Text>
    </Placa>
  );
}
