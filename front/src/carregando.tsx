// O que a tela mostra enquanto os dados não chegam: blocos no lugar e na altura do que vem, sem frase à vista. Quem usa
// leitor de tela ouve `oque`. Espera que precisa de explicação (Receita, SEFAZ, leitura da DANFE) tem a frase dela.
import { useEffect, useState, type ReactNode } from 'react';
import { Platform, StyleSheet, View, type DimensionValue } from 'react-native';

import { Botao } from './componentes';
import { Aviso, botoes, CartoesDeNota, e, Lista, Placa, Tela, useLargo, useRecolhido } from './pecas';
import { tentarDeNovo } from './sinal';
import { alvo, anima, cor, espaco, raio } from './tema';

const DEMORA = 10_000;

/** Os blocos de uma espera. Passou de 10 segundos, saem eles e entra o aviso com o Tentar de novo: bloco não fica para sempre. */
/** `vao`: o espaço entre eles; sem ele, o da tela. `demorou`: o que já dá para fazer sem os dados. */
export function Carregando({ oque, vao, demorou, children }: { oque: string; vao?: number; demorou?: ReactNode; children: ReactNode }) {
  const gap = vao ?? (useLargo() ? espaco.vaoLargo : espaco.vao);
  const [tarde, setTarde] = useState(false);
  useEffect(() => {
    const relogio = setTimeout(() => setTarde(true), DEMORA);
    return () => clearTimeout(relogio);
  }, [tarde]);
  // O app instalado não tem página para recarregar: as telas buscam de novo.
  const deNovo = () => (Platform.OS === 'web' ? globalThis.location.reload() : (setTarde(false), tentarDeNovo()));
  if (tarde)
    return (
      <View style={{ gap }}>
        <Aviso tom="aviso" titulo="Está demorando mais que o normal" texto="O sinal pode estar fraco. Espere um pouco ou tente de novo." />
        <Botao e={botoes} secundario texto="Tentar de novo" acao={deNovo} />
        {demorou}
      </View>
    );
  return <View role="status" aria-label={oque} style={{ gap }}>{children}</View>;
}

/** A tela pronta entra por cima dos blocos numa passagem curta, só de opacidade: nada anda. */
export const Chegou = ({ children }: { children: ReactNode }) => <View style={[{ flex: 1 }, anima.surge]}>{children}</View>;

/** Uma linha de texto: `a` é a altura da linha de verdade, e a barra fica no meio dela. */
export const Osso = ({ l = '100%', a = 26, id }: { l?: DimensionValue; a?: number; id?: string }) => (
  <View testID={id} style={{ height: a, width: l, justifyContent: 'center' }}>
    <View style={[estilos.osso, { height: Math.round(a * 0.62) }]} />
  </View>
);

/** Selo, botão e outros blocos cheios. */
export const Bloco = ({ l = '100%', a = alvo.botao, r = raio.botao }: { l?: DimensionValue; a?: number; r?: number }) => (
  <View style={[estilos.osso, { width: l, height: a, borderRadius: r }]} />
);
export const OssoSelo = () => <Bloco l={124} a={30} r={raio.redondo} />;

/** O título que só se sabe com os dados. `linhas`: quantas ele ocupa no celular; no computador cabe em uma. `ouvir`: com o botão ao lado. */
export function OssoTitulo({ linhas = 1, ouvir }: { linhas?: number; ouvir?: boolean }) {
  const largo = useLargo();
  const texto = (
    <View testID="titulo-carregando">
      {(largo || linhas === 1 ? ['62%'] : ['80%', '88%', '46%'].slice(-linhas)).map((l) => <Osso key={l} l={l as DimensionValue} a={largo ? 44 : 34} />)}
    </View>
  );
  if (!ouvir) return texto;
  return (
    <View style={e.comOuvir}>
      <View style={[e.encolhe, e.aoLadoDoOuvir]}>{texto}</View>
      <Bloco l={76} a={76} r={raio.placa} />
    </View>
  );
}

const vezes = (n: number) => Array.from({ length: n }, (_, i) => i);
const LARGURAS = ['72%', '58%', '66%', '50%'] as const;
const largura = (i: number) => LARGURAS[i % LARGURAS.length];

/** As linhas de LinhaLink. */
export const OssoLinhas = ({ n, icone, selo, justa }: { n: number; icone?: boolean; selo?: boolean; justa?: boolean }) => (
  <Lista justa={justa}>
    {vezes(n).map((i) => (
      <View key={i} style={e.linhaLink}>
        {icone ? <View style={[e.icone, estilos.osso, estilos.icone]} /> : null}
        <View style={e.encolhe}>
          <Osso l={largura(i)} />
          {selo ? <View style={e.seloDaLinha}><OssoSelo /></View> : <Osso l={largura(i + 1)} a={22} />}
        </View>
      </View>
    ))}
  </Lista>
);

/** Os cartões de LinhaNota, no celular: o selo, as duas cidades, o valor e o remetente com a data. */
export const OssoNotas = ({ n }: { n: number }) => (
  <CartoesDeNota>
    {vezes(n).map((i) => (
      <View key={i} style={e.cartao}>
        <View style={e.dentroDoCartao}>
          <OssoSelo />
          <View><Osso l={largura(i + 1)} /><View style={{ height: 4 }} /><Osso l={largura(i)} /></View>
          <Osso l="46%" a={30} />
          <View style={e.peDoCartao}><View style={e.encolhe}><Osso l={largura(i + 1)} a={22} /></View><Osso l={44} a={22} /></View>
        </View>
        <View style={{ width: 24 }} />
      </View>
    ))}
  </CartoesDeNota>
);

/** As linhas de TabelaDeNotas, no computador, embaixo do cabeçalho de verdade e nas colunas dele (COLUNA, em pecas.tsx). */
export function OssoTabela({ n }: { n: number }) {
  const semCte = useRecolhido();
  return vezes(n).map((i) => (
    <View key={i} style={[e.linhaTabela, e.linhaDaTabela]}>
      <View style={{ flex: 3, minWidth: 0 }}><Osso l="40%" /><Osso l={largura(i)} /></View>
      <View style={{ flex: 2, minWidth: 0 }}><Osso l={largura(i + 1)} /></View>
      {semCte ? null : <View style={{ width: 104 }}><Osso l="40%" /></View>}
      <View style={{ width: 206 }}><OssoSelo /></View>
      <Osso l={56} />
      <Osso l={148} />
    </View>
  ));
}

/** As linhas de Dados: o rótulo e o valor. */
export const OssoDados = ({ n }: { n: number }) => (
  <View>
    {vezes(n).map((i) => <View key={i} style={e.dado}><Osso l="34%" /><Osso l={i % 2 ? '28%' : '42%'} /></View>)}
  </View>
);

/** Os campos de um formulário: o rótulo e a caixa. */
export const OssoCampos = ({ n }: { n: number }) => vezes(n).map((i) => <View key={i} style={botoes.campo}><Osso l={largura(i + 1)} /><Bloco r={raio.campo} /></View>);

/** De um lugar a outro, e o botão. */
export const OssoTrajeto = ({ botao = alvo.botao }: { botao?: number }) => (
  <>
    <View style={{ gap: 12 }}><Osso l="58%" /><Osso l="50%" /></View>
    <Osso l="44%" />
    <Bloco a={botao} />
  </>
);

/** Uma placa cujo título ainda não se sabe. */
export const OssoPlaca = ({ children }: { children: ReactNode }) => <Placa><Osso l="56%" a={30} />{children}</Placa>;

/** A tela inteira esperando: o que já se sabe fica em `topo`, de verdade. */
export const TelaCarregando = ({ oque, estreita, topo, children }: { oque: string; estreita?: boolean; topo?: ReactNode; children: ReactNode }) => (
  <Tela estreita={estreita}>
    {topo}
    <Carregando oque={oque}>{children}</Carregando>
  </Tela>
);

const estilos = StyleSheet.create({
  osso: { backgroundColor: cor.placa2, borderRadius: 8 },
  icone: { borderTopLeftRadius: 24, borderTopRightRadius: 24, borderBottomRightRadius: 24, borderBottomLeftRadius: 16 },
  entre: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
});
