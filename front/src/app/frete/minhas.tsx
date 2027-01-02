import { Link } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, OssoLinhas, OssoPlaca } from '../../carregando';
import { Botao } from '../../componentes';
import { doAnuncio, FECHADO, quando, toneladas, type Carga } from '../../frete';
import { Aviso, BotaoLink, botoes, Colunas, e, Lista, LinkTexto, Placa, Recolhido, SeloDoFrete, Tela, Titulo, useLargo, Vazio } from '../../pecas';
import { useAoVoltar } from '../../reler';
import { alvo, cor } from '../../tema';
import { porque } from '../../mensagem';

type Minha = Carga & { caminhoes?: number };
const TERMINADAS = ['Vencida', 'Cancelada'];

/** Minhas Cargas (#93, #127): primeiro a que está pausada, com o motivo; depois as abertas; as contratadas e as que terminaram, recolhidas. */
export default function Minhas() {
  const [cargas, setCargas] = useState<Minha[]>();
  const [erro, setErro] = useState('');
  const vez = useRef(0); // só vale a última leitura: a de antes pode chegar depois
  const ler = useCallback(async () => {
    const minha = ++vez.current;
    const [lidas, motivo] = await chamar('rota.frete.carga.minhas').then((r: Minha[]) => [r, ''] as const, (falha: Error) => [undefined, porque(falha)] as const);
    if (minha !== vez.current) return;
    if (lidas) setCargas(lidas);
    setErro(motivo);
  }, []);
  useAoVoltar(ler);

  if (erro === FECHADO) return <Tela><Titulo>Minhas Cargas</Titulo><Aviso texto={erro} /></Tela>;
  const pausadas = cargas?.filter((c) => c.situacao === 'Pausada') ?? [];
  const contratadas = cargas?.filter((c) => c.situacao === 'Contratada') ?? [];
  const terminadas = cargas?.filter((c) => TERMINADAS.includes(c.situacao)) ?? [];
  const abertas = cargas?.filter((c) => ![pausadas, contratadas, terminadas].some((grupo) => grupo.includes(c))) ?? [];
  return (
    <Tela>
      <View style={e.entre}>
        <View style={e.divideLinha}><Titulo>Minhas Cargas</Titulo></View>
        {!!cargas?.length && <Publicar />}
      </View>
      <Aviso texto={erro} />
      {!cargas && !erro && <Carregando oque="Buscando as suas Cargas"><OssoPlaca><OssoLinhas n={3} selo /></OssoPlaca></Carregando>}
      {!cargas && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={ler} />}
      {cargas?.length === 0 && <Vazio titulo="Você ainda não publicou nenhuma Carga" texto="Publique a primeira. Os candidatos e a contratação aparecem no detalhe dela."><Publicar /></Vazio>}
      {!!pausadas.length && <Placa titulo="Precisa de você"><AsCargas cargas={pausadas} /></Placa>}
      {!!abertas.length && <Placa titulo="Abertas"><AsCargas cargas={abertas} /></Placa>}
      {!!contratadas.length && (
        <Placa>
          <Recolhido nivel={2} titulo={`Contratadas (${contratadas.length})`} aberto={!pausadas.length && !abertas.length}>
            <LinkTexto href="/frete/fretes" texto="Acompanhar em Meus Fretes" />
            <AsCargas cargas={contratadas} />
          </Recolhido>
        </Placa>
      )}
      {!!terminadas.length && <Placa><Recolhido nivel={2} titulo={`Terminadas (${terminadas.length})`}><AsCargas cargas={terminadas} /></Recolhido></Placa>}
    </Tela>
  );
}

const Publicar = () => <BotaoLink href="/frete/publicar" texto="Publicar Carga" icone="send" />;

/** Uma embaixo da outra no celular; no computador, em tabela. */
function AsCargas({ cargas }: { cargas: Minha[] }) {
  const largo = useLargo();
  const semCarga = useWindowDimensions().width < 1366; // com menos, a coluna Carga corta a palavra: ela vai embaixo da rota
  return (
    <View>
      {largo && (
        <Colunas
          de={([['rota', 'Rota'], ['carga', 'Carga'], ['coleta', 'Coleta até'], ['situacao', 'Situação'], ['valor', 'Valor']] as const)
            .filter(([coluna]) => coluna !== 'carga' || !semCarga)
            .map(([coluna, titulo]) => [titulo, estilo[coluna]] as const)}
        />
      )}
      <Lista>{cargas.map((c) => <UmaCarga key={c.name} c={c} largo={largo} semCarga={semCarga} />)}</Lista>
    </View>
  );
}

function UmaCarga({ c, largo, semCarga }: { c: Minha; largo: boolean; semCarga: boolean }) {
  const rota = `${c.origem} para ${c.destino}`;
  const [valor, imposto] = doAnuncio(c);
  const oQue = `${toneladas(c.peso_kg)} de ${c.produto}`;
  const varios = (c.caminhoes ?? 1) > 1 ? `, em ${c.caminhoes} caminhões` : '';
  const nome = `${rota}: ${c.situacao}. ${c.valor_anuncio}. ${oQue}${varios}. ${c.modalidade}. Coleta até ${quando(c.coleta_fim)}.`;
  return (
    <View role="article" aria-label={`Carga ${c.name}`} style={{ gap: 10 }}>
      <Link href={{ pathname: '/frete/carga', params: { c: c.name } }} asChild>
        <Pressable role="link" aria-label={nome} style={largo ? undefined : estilo.linha}>
          {largo ? (
            <View style={[e.linhaTabela, { minHeight: 56 }]}>
              <View style={estilo.rota}>
                <Text style={e.forte}>{rota}</Text>
                <Text style={e.apoio}>{semCarga ? `${oQue}${varios}. ${c.modalidade}` : c.modalidade}</Text>
              </View>
              {!semCarga && <Text style={[e.texto, estilo.carga]}>{`${oQue}${varios}`}</Text>}
              <Text style={[e.apoio, estilo.coleta]}>{quando(c.coleta_fim)}</Text>
              <View style={estilo.situacao}><SeloDoFrete situacao={c.situacao} /></View>
              <View style={estilo.valor}>
                <Text style={[e.forte, e.numero, { textAlign: 'right' }]}>{valor}</Text>
                <Text style={[e.apoio, { textAlign: 'right' }]}>{imposto}</Text>
              </View>
            </View>
          ) : (
            <>
              <View style={e.entre}>
                <Text style={[e.forte, e.divideLinha]}>{rota}</Text>
                <SeloDoFrete situacao={c.situacao} />
              </View>
              <Text style={e.texto}>{c.valor_anuncio}</Text>
              <Text style={e.apoio}>{`${oQue}${varios}. ${c.modalidade}. Coleta até ${quando(c.coleta_fim)}.`}</Text>
            </>
          )}
        </Pressable>
      </Link>
      <Aviso tom="aviso" texto={c.motivo_da_pausa ?? ''} />
    </View>
  );
}

const estilo = StyleSheet.create({
  linha: { gap: 6, minHeight: alvo.minimo },
  rota: { flex: 3, minWidth: 0 },
  carga: { flex: 2, minWidth: 0, color: cor.tinta },
  coleta: { width: 90 },
  situacao: { width: 230 },
  valor: { width: 190, textAlign: 'right' },
});
