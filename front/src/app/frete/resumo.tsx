// Resumo do mês (#107, #127): o recebido primeiro, depois a receber, Estadias e despesas, cada valor com a origem. Sem imposto. PDF ou CSV.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, Osso, OssoDados, OssoPlaca } from '../../carregando';
import { compartilhar } from '../../compartilhar';
import { Botao, useAcao } from '../../componentes';
import { dia, FECHADO, real } from '../../frete';
import { Aviso, botoes, Coluna, Colunas, Dados, Duas, e, Lista, Placa, Tela, Texto, Titulo, useLargo, Valor } from '../../pecas';
import { useNaVolta } from '../../reler';

const API = 'rota.frete.resumo.';
const GRUPOS = ['Recebido', 'A receber', 'Estadias', 'Despesas'] as const;
type Linha = { grupo: string; data?: string | null; o_que: string; rota: string; externo: boolean; contratante: string; valor: number; origem: string; nota?: string | null };
type DoMes = { mes: string; totais: Record<(typeof GRUPOS)[number], number>; linhas: Linha[]; aviso: string; sobre_estadias: string };

const outroMes = (mes: string, passo: number) => {
  const [ano, m] = mes.split('-').map(Number);
  return new Date(Date.UTC(ano, m - 1 + passo, 1)).toISOString().slice(0, 7);
};
const porExtenso = (mes: string) => new Date(`${mes}-01T00:00:00Z`).toLocaleDateString('pt-BR', { month: 'long', year: 'numeric', timeZone: 'UTC' });

export default function ResumoDoMes() {
  const [tela, setTela] = useState<DoMes>();
  const { erro, ocupado, agir, calado } = useAcao();
  const vez = useRef(0); // só vale a leitura mais nova: o mês que a pessoa acabou de pedir
  const ler = useCallback(async (mes?: string) => {
    const esta = ++vez.current;
    const t = await chamar(`${API}do_mes`, { mes });
    if (esta === vez.current) setTela(t);
  }, []);
  useEffect(() => void agir(ler), [agir, ler]);
  useNaVolta(() => calado(() => ler(tela?.mes)));
  // `false`: sem cópia no aparelho, porque o arquivo leva o nome de quem contratou.
  const baixar = (formato: 'pdf' | 'csv', tipo: string) =>
    agir(() => compartilhar(`/api/method/${API}baixar?mes=${tela!.mes}&formato=${formato}`, `resumo-${tela!.mes}.${formato}`, tipo, false, false));

  if (erro === FECHADO) return <Tela estreita><Titulo>Resumo do mês</Titulo><Aviso texto={erro} /></Tela>;
  return (
    <Tela>
      <Titulo>Resumo do mês</Titulo>
      <Aviso texto={erro} />
      {!tela && !erro && <Carregando oque="Buscando o resumo do mês"><OssoPlaca><Osso l="56%" a={50} /></OssoPlaca><OssoPlaca><OssoDados n={4} /></OssoPlaca></Carregando>}
      {!tela && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />}
      {!!tela && (
        <>
          <Duas>
            <Coluna>
              <View role="group" aria-label={`Recebido em ${porExtenso(tela.mes)}`}>
                <Placa viva titulo="Recebido" fala={`Recebido em ${porExtenso(tela.mes)}: ${GRUPOS.map((g) => (g === 'Recebido' ? real(tela.totais[g]) : `${g}: ${real(tela.totais[g])}`)).join('. ')}.`}>
                  <Valor viva>{real(tela.totais.Recebido)}</Valor>
                  <Text role="status" aria-live="polite" style={[e.texto, e.sobreMarca]}>{porExtenso(tela.mes)}</Text>
                </Placa>
              </View>
            </Coluna>
            <Coluna estreita>
              <Placa titulo="O resto do mês">
                <Dados linhas={GRUPOS.slice(1).map((g) => [g, real(tela.totais[g])])} />
                <Texto apoio>{tela.sobre_estadias}</Texto>
              </Placa>
            </Coluna>
          </Duas>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12 }}>
            <Botao e={botoes} secundario texto="Mês anterior" ocupado={ocupado} acao={() => agir(() => ler(outroMes(tela.mes, -1)))} />
            <Botao e={botoes} secundario texto="Mês seguinte" ocupado={ocupado} acao={() => agir(() => ler(outroMes(tela.mes, 1)))} />
          </View>
          {GRUPOS.map((grupo) => <Grupo key={grupo} grupo={grupo} total={tela.totais[grupo]} linhas={tela.linhas.filter((l) => l.grupo === grupo)} />)}
          <Texto apoio>{tela.aviso}</Texto>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12 }}>
            <Botao e={botoes} icone="download" texto="Baixar em PDF" ocupado={ocupado} acao={() => baixar('pdf', 'application/pdf')} />
            <Botao e={botoes} secundario icone="download" texto="Baixar em CSV, para planilha" ocupado={ocupado} acao={() => baixar('csv', 'text/csv')} />
          </View>
        </>
      )}
    </Tela>
  );
}

// No computador cada grupo é uma tabela.
const COLUNA = { data: { width: 104 }, oque: { flex: 2, minWidth: 0 }, frete: { flex: 3, minWidth: 0 }, origem: { flex: 3, minWidth: 0 }, valor: { width: 124, textAlign: 'right' } } as const;

function Grupo({ grupo, total, linhas }: { grupo: string; total: number; linhas: Linha[] }) {
  const tabela = useLargo();
  return (
    <View role="group" aria-label={`${grupo}: ${real(total)}`}>
      <Placa titulo={grupo} ao_lado={<Text style={[e.forte, e.numero]}>{real(total)}</Text>}>
        {!linhas.length && <Texto apoio>Nada neste mês.</Texto>}
        {tabela && !!linhas.length && (
          <Colunas de={([['data', 'Data'], ['oque', 'O que é'], ['frete', 'Frete'], ['origem', 'Origem'], ['valor', 'Valor']] as const).map(([c, t]) => [t, COLUNA[c]] as const)} />
        )}
        {!!linhas.length && (
          <Lista>
            {linhas.map((l, i) => {
              const frete = `${l.rota}${l.externo ? ' (Frete externo)' : ''}`;
              return (
                <View key={i} role="article" aria-label={`${l.o_que}, ${real(l.valor)}. Origem: ${l.origem}`} style={tabela ? e.linhaTabela : { gap: 4 }}>
                  {tabela ? (
                    <>
                      <Text style={[e.apoio, e.numero, COLUNA.data]}>{l.data ? dia(l.data) : ''}</Text>
                      <Text style={[e.forte, COLUNA.oque]}>{l.o_que}</Text>
                      <View style={COLUNA.frete}><Texto>{frete}</Texto><Texto apoio>{l.contratante}</Texto></View>
                      <Text style={[e.apoio, COLUNA.origem]}>{[l.origem, l.nota].filter(Boolean).join('. ')}</Text>
                      <Text style={[e.forte, e.numero, COLUNA.valor]}>{real(l.valor)}</Text>
                    </>
                  ) : (
                    <>
                      <View style={e.entre}>
                        <Text style={[e.forte, e.divideLinha]}>{l.o_que}</Text>
                        <Text style={[e.forte, e.numero]}>{real(l.valor)}</Text>
                      </View>
                      <Texto apoio>{[l.data && dia(l.data), frete, l.contratante].filter(Boolean).join('. ')}</Texto>
                      <Texto apoio>{`Origem: ${l.origem}.${l.nota ? ` ${l.nota}.` : ''}`}</Texto>
                    </>
                  )}
                </View>
              );
            })}
          </Lista>
        )}
      </Placa>
    </View>
  );
}
