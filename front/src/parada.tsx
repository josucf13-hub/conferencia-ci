// A coleta ou a entrega que se escreve em Publicar Carga (#93) e em Frete externo (#107).
import { Children, type Dispatch, type ReactNode, type SetStateAction } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Botao, Campo, Escolha } from './componentes';
import { PERIGOSA, TIPOS_DE_CARGA, paraOServidor, quando } from './frete';
import { botoes, daEscolha, e, Texto } from './pecas';
import { PontoDaParada, type Marcado } from './ponto-da-parada';

export const TIPOS = { ...Object.fromEntries(TIPOS_DE_CARGA.map((t) => [t, t])), [PERIGOSA]: 'É carga perigosa' };
export const SIM_NAO = { '1': 'Sim', '0': 'Não' };
export const QUEM_PAGA = Object.fromEntries(['Remetente', 'Expedidor', 'Recebedor', 'Destinatário', 'Outro'].map((q) => [q, q]));
export const FORMAS = { PIX: 'PIX', 'Transferência bancária': 'Transferência bancária' };
export const parada = (tipo: string) => ({ tipo, cep: '', municipio: '', uf: '', endereco: '', janela_inicio: '', janela_fim: '', tem_internet: '0' });
export type Parada = ReturnType<typeof parada> & Marcado;
// O ponto confirmado vale para um CEP: mudou o CEP, cai (#94b).
const SEM_PONTO: Marcado = { latitude: undefined, longitude: undefined, aviso: undefined };

export const doServidor = (paradas: Parada[]) =>
  paradas.map(({ aviso: _aviso, ...p }) => ({ ...p, janela_inicio: paraOServidor(p.janela_inicio), janela_fim: paraOServidor(p.janela_fim), tem_internet: Number(p.tem_internet) }));
/** A entrega de outro Frete, como o servidor a guarda, já no formulário: é o restante da mesma carga (#110). */
export const daEntrega = ({ cep, municipio, uf, endereco, latitude, longitude, janela_inicio, janela_fim, tem_internet }: any): Parada => ({
  ...parada('Entrega'), cep, municipio, uf, endereco, latitude, longitude, janela_inicio: quando(janela_inicio), janela_fim: quando(janela_fim), tem_internet: String(tem_internet ?? 0),
});

/** O título de uma parte do bloco. */
export const Parte = ({ titulo }: { titulo: string }) => <Text role="heading" aria-level={3} style={[e.forte, estilo.parte]}>{titulo}</Text>;
/** Dois campos curtos na mesma linha, quando cabem. */
export const Par = ({ children }: { children: ReactNode }) => <View style={estilo.par}>{Children.map(children, (campo) => (campo ? <View style={estilo.meio}>{campo}</View> : null))}</View>;

/** `naPlaca`: o título já é o da placa. */
export function BlocoDaParada({ titulo, naPlaca, p, mudar }: { titulo: string; naPlaca?: boolean; p: Parada; mudar: Dispatch<SetStateAction<Parada>> }) {
  const nome = titulo.toLowerCase();
  const campo = (rotulo: string, chave: 'municipio' | 'endereco' | 'janela_inicio' | 'janela_fim', formato?: 'data_hora') => <Campo e={botoes} rotulo={rotulo} formato={formato} valor={p[chave]} mudar={(v) => mudar({ ...p, [chave]: v })} />;
  return (
    <View role="group" aria-label={titulo} style={{ gap: 14 }}>
      {!naPlaca && <Parte titulo={titulo} />}
      <Campo e={botoes} rotulo={`CEP da ${nome}`} formato="cep" valor={p.cep} mudar={(cep) => mudar({ ...p, ...SEM_PONTO, cep })} />
      <Par>
        {campo(`Município da ${nome}`, 'municipio')}
        <Campo e={botoes} rotulo={`UF da ${nome}`} valor={p.uf} mudar={(uf) => mudar({ ...p, uf: uf.toUpperCase() })} maxLength={2} />
      </Par>
      {campo(`Endereço da ${nome}`, 'endereco')}
      <PontoDaParada nome={nome} cep={p.cep} municipio={p.municipio} uf={p.uf} marcado={p} mudar={(ponto) => mudar((atual) => (atual.cep === p.cep ? { ...atual, ...SEM_PONTO, ...ponto } : atual))} />
      <Texto apoio>Escreva as datas assim: 31/12/2026 08:00. Vale o horário de Brasília.</Texto>
      <Par>
        {campo(`Janela da ${nome}: início (dia/mês/ano hora:minuto)`, 'janela_inicio', 'data_hora')}
        {campo(`Janela da ${nome}: fim (dia/mês/ano hora:minuto)`, 'janela_fim', 'data_hora')}
      </Par>
      <Escolha e={daEscolha} rotulo={`Tem internet na ${nome}`} opcoes={SIM_NAO} valor={p.tem_internet} mudar={(tem_internet) => mudar({ ...p, tem_internet })} />
    </View>
  );
}

/** "Coleta", ou "Coleta 2" quando há mais de uma. */
export const nomeDaParada = (tipo: string, quantas: number, i: number) => (quantas > 1 ? `${tipo} ${i + 1}` : tipo);

type DoTipo = { tipo: 'Coleta' | 'Entrega'; lista: Parada[]; mudar: Dispatch<SetStateAction<Parada[]>>; fixas?: boolean; naPlaca?: boolean };
/** As coletas, ou as entregas, na ordem em que o caminhão passa. Só sai a última, para o peso das outras não mudar de lugar.
 *  `naPlaca`: a única Parada da placa já tem o nome no título dela. */
export function AsParadas({ tipo, lista, mudar, fixas, naPlaca }: DoTipo) {
  const qual = tipo.toLowerCase();
  return (
    <>
      {lista.map((p, i) => (
        <BlocoDaParada key={i} titulo={nomeDaParada(tipo, lista.length, i)} naPlaca={naPlaca && lista.length === 1} p={p} mudar={(novo) => mudar((atual) => atual.map((x, n) => (n !== i ? x : typeof novo === 'function' ? novo(x) : novo)))} />
      ))}
      {!fixas && <Botao e={botoes} secundario icone="plus" texto={`Incluir outra ${qual}`} acao={() => mudar((atual) => [...atual, parada(tipo)])} />}
      {!fixas && lista.length > 1 && <Botao e={botoes} secundario icone="x" texto={`Tirar a ${qual} ${lista.length}`} acao={() => mudar((atual) => atual.slice(0, -1))} />}
    </>
  );
}

const estilo = StyleSheet.create({
  parte: { fontSize: 20, lineHeight: 28 },
  par: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'flex-end', gap: 14 },
  meio: { flexGrow: 1, flexShrink: 1, flexBasis: 220, minWidth: 0 },
});
