// Despesas da Viagem (#107, #127): o total, lançar e o que já foi lançado, só de quem tem o caminhão. O app não lê o cupom.
import { useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../../api';
import { Bloco, Carregando, Osso, OssoCampos, OssoPlaca } from '../../carregando';
import { abrir } from '../../compartilhar';
import { Botao, Campo, Escolha, useAcao } from '../../componentes';
import { Foto } from '../../foto';
import { dia, FECHADO, real } from '../../frete';
import { dinheiro } from '../../dinheiro';
import { Aviso, botoes, Coluna, Colunas, daEscolha, Duas, e, Lista, Placa, Tela, Texto, Titulo, useLargo, Valor, Vazio, Voltar } from '../../pecas';
import { useNaVolta } from '../../reler';
import { sha256 } from '../../viagem';
import { CampoData } from '../../data';

const API = 'rota.frete.despesa.';
type Despesa = { name: string; tipo: string; valor: number; data: string; descricao?: string | null; foto: boolean };
type DaViagem = { viagem: string; tipos: string[]; hoje: string; despesas: Despesa[]; total: number };
type Nova = { tipo: string; valor: string; data?: string; descricao: string }; // sem `data`, vale a de hoje
const VAZIA: Nova = { tipo: '', valor: '', descricao: '' };

export default function Despesas() {
  const { v, f } = useLocalSearchParams<{ v: string; f?: string }>();
  const [tela, setTela] = useState<DaViagem>();
  const [nova, setNova] = useState(VAZIA);
  const [foto, setFoto] = useState('');
  const [fotografando, setFotografando] = useState(false);
  const [recado, setRecado] = useState('');
  const { erro, ocupado, agir, calado } = useAcao();
  const lancando = useAcao();
  const vez = useRef(0); // a leitura que ficou para trás não passa por cima da resposta de uma ação
  const mostrar = (t: DaViagem) => {
    vez.current++;
    setTela(t);
  };
  const ler = useCallback(async () => {
    const esta = ++vez.current;
    const t = await chamar(`${API}da_viagem`, { viagem: v });
    if (esta === vez.current) setTela(t);
  }, [v]);
  useEffect(() => void agir(ler), [agir, ler]);
  useNaVolta(() => calado(ler));

  const data = nova.data ?? tela?.hoje.slice(0, 10) ?? '';
  const lancar = () => lancando.agir(async () => {
    setRecado('');
    const valor = dinheiro(nova.valor) || 0;
    mostrar(await chamar(`${API}lancar`, { ...nova, viagem: v, valor, data, ...(foto ? { foto, foto_hash: await sha256(foto) } : {}) }));
    setRecado(`Despesa lançada: ${nova.tipo}, ${real(Number(valor))}.`);
    setFoto('');
    setNova(VAZIA);
  });
  if (erro === FECHADO) return <Tela estreita><Titulo>Despesas da Viagem</Titulo><Aviso texto={erro} /></Tela>;
  if (fotografando)
    return (
      <Tela estreita>
        <Titulo>Despesas da Viagem</Titulo>
        <Placa><View>
          <Foto pedido="Fotografe o comprovante inteiro e de perto. O app guarda a foto e não lê o valor." aoTirar={async (f) => { setFoto(f); setFotografando(false); }} cancelar={() => setFotografando(false)} />
        </View></Placa>
      </Tela>
    );
  return (
    <Tela estreita={!tela?.despesas.length}>
      {!!f && <Voltar href={{ pathname: '/frete/viagem', params: { f } }} texto="Voltar à Viagem" />}
      <Titulo>Despesas da Viagem</Titulo>
      <Texto apoio>Só você vê. Elas entram no resumo do mês e não mudam o valor do Frete.</Texto>
      <Aviso texto={erro} />
      {!tela && !erro && <Carregando oque="Buscando as despesas"><OssoPlaca><Osso l="56%" a={50} /></OssoPlaca><OssoPlaca><OssoCampos n={3} /><Bloco /></OssoPlaca></Carregando>}
      {!tela && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />}
      {!!tela && (
        <>
          {tela.despesas.length ? (
            <View role="group" aria-label="Total das despesas">
              <Placa viva titulo="Total das despesas" fala={`Total das despesas desta Viagem: ${real(tela.total)}.`}><Valor viva>{real(tela.total)}</Valor></Placa>
            </View>
          ) : <Vazio titulo="Nenhuma despesa lançada" texto="Lance o que você gastou nesta Viagem. O total aparece aqui." />}
          <Duas>
            <Coluna estreita={!!tela.despesas.length}>
              <Placa titulo="Lançar despesa">
                <Escolha e={daEscolha} rotulo="Tipo" opcoes={Object.fromEntries(tela.tipos.map((t) => [t, t]))} valor={nova.tipo} mudar={(tipo) => setNova({ ...nova, tipo })} />
                <Campo e={botoes} rotulo="Valor (R$)" formato="dinheiro" valor={nova.valor} mudar={(valor) => setNova({ ...nova, valor })} />
                <CampoData e={botoes} rotulo="Data (dia/mês/ano)" valor={data} mudar={(d) => setNova({ ...nova, data: d })} />
                <Campo e={botoes} rotulo="Descrição, se quiser" valor={nova.descricao} mudar={(descricao) => setNova({ ...nova, descricao })} maxLength={140} />
                {!!foto && <Aviso tom="ok" texto="Foto pronta para enviar." />}
                <Botao e={botoes} secundario icone="camera" texto={foto ? 'Tirar outra foto' : 'Fotografar o comprovante, se quiser'} acao={() => setFotografando(true)} />
                <Aviso texto={lancando.erro} />
                <Aviso tom="ok" texto={recado} />
                <Botao e={botoes} texto="Lançar despesa" ocupado={lancando.ocupado} acao={lancar} />
              </Placa>
            </Coluna>
            {!!tela.despesas.length && (
              <Coluna>
                <Placa titulo="Já lançadas"><Lancadas despesas={tela.despesas} mostrar={mostrar} dizer={setRecado} /></Placa>
              </Coluna>
            )}
          </Duas>
        </>
      )}
    </Tela>
  );
}

// No computador as despesas são uma tabela: Data, Tipo (com a descrição embaixo) e Valor, com as ações embaixo de cada linha.
const COLUNA = { data: { width: 104 }, tipo: { flex: 1, minWidth: 0 }, valor: { width: 124, textAlign: 'right' } } as const;
const emLinha = { ...botoes, botaoSecundario: { alignSelf: 'flex-start' }, textoSecundario: e.linkTexto };

function Lancadas({ despesas, mostrar, dizer }: { despesas: Despesa[]; mostrar: (t: DaViagem) => void; dizer: (recado: string) => void }) {
  const [apagando, setApagando] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const tabela = useLargo();
  return (
    <>
      <Aviso texto={erro} />
      {tabela && (
        <Colunas de={([['data', 'Data'], ['tipo', 'Tipo'], ['valor', 'Valor']] as const).map(([c, t]) => [t, COLUNA[c]] as const)} />
      )}
      <Lista>
        {despesas.map((d) => {
          const qual = `${d.tipo}, ${real(d.valor)}`;
          return (
            <View key={d.name} role="article" aria-label={qual} style={{ gap: 4 }}>
              {tabela ? (
                <View style={e.linhaTabela}>
                  <Text style={[e.apoio, e.numero, COLUNA.data]}>{dia(d.data)}</Text>
                  <View style={COLUNA.tipo}>
                    <Text style={e.forte}>{d.tipo}</Text>
                    {!!d.descricao && <Text style={e.apoio}>{d.descricao}</Text>}
                  </View>
                  <Text style={[e.forte, e.numero, COLUNA.valor]}>{real(d.valor)}</Text>
                </View>
              ) : (
                <>
                  <View style={e.entre}>
                    <Text style={[e.forte, e.divideLinha]}>{d.tipo}</Text>
                    <Text style={[e.forte, e.numero]}>{real(d.valor)}</Text>
                  </View>
                  <Texto apoio>{[dia(d.data), d.descricao].filter(Boolean).join('. ')}</Texto>
                </>
              )}
              {apagando === d.name ? (
                <View style={{ gap: 10 }}>
                  <Botao e={botoes} secundario icone="trash-2" texto={d.foto ? 'Confirmar: apagar a despesa e a foto' : 'Confirmar: apagar a despesa'} ocupado={ocupado} acao={() => agir(async () => { dizer(''); mostrar(await chamar(`${API}apagar`, { despesa: d.name })); setApagando(''); dizer(`Despesa apagada: ${qual}.`); })} />
                  <Botao e={botoes} secundario texto="Não apagar" ocupado={ocupado} acao={() => setApagando('')} />
                </View>
              ) : (
                <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 24 }}>
                  {d.foto && <Botao e={emLinha} secundario texto="Ver a foto" nome={`Ver a foto, ${qual}, ${dia(d.data)}`} ocupado={ocupado} acao={() => agir(() => abrir(`/api/method/${API}foto?despesa=${d.name}`, `${d.name}.jpg`, 'image/jpeg'))} />}
                  <Botao e={emLinha} secundario texto="Apagar" nome={`Apagar, ${qual}, ${dia(d.data)}`} ocupado={ocupado} acao={() => setApagando(d.name)} />
                </View>
              )}
            </View>
          );
        })}
      </Lista>
    </>
  );
}
