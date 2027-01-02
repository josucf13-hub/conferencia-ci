// Frete externo (#107, #127): o que o Caminhoneiro fechou fora do app. Sem `f`, o registro; com ele, o CIOT e o piso.
// Quem contratou não tem conta: o nome e o documento dele só aparecem aqui, para quem registrou.
import { router, useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, OssoCampos, OssoDados, OssoPlaca } from '../../carregando';
import { CiotDoFrete } from '../../ciot';
import { Botao, Campo, Escolha, useAcao } from '../../componentes';
import { comPeso, Divisao, osPares, PesoDasEntregas, type Ajustes } from '../../divisao';
import { FECHADO, TIPOS_DE_CARGA, pagamento, real, type FreteFechado, type LinhaDaDivisao } from '../../frete';
import { dinheiro } from '../../dinheiro';
import { AsParadas, FORMAS, QUEM_PAGA, doServidor, parada, type Parada } from '../../parada';
import { Aviso, BotaoLink, botoes, Coluna, Dados, daEscolha, documento, Duas, e, LinkTexto, Marcar, Placa, SeloDoFrete, Tela, Texto, Titulo, Valor } from '../../pecas';
import { useNaVolta } from '../../reler';
import * as br from '../../formatos';

const API = 'rota.frete.externo.';
const TIPOS = Object.fromEntries(TIPOS_DE_CARGA.map((t) => [t, t]));
type Veiculo = { name: string; tipo: string; placa: string };
type DoExterno = { veiculos: Veiculo[]; frete: (FreteFechado & { contratante_documento: string; divisao?: LinhaDaDivisao[]; paradas?: { municipio: string; uf: string }[] }) | null };
type Conta = { de: string; divisao: LinhaDaDivisao[]; avisos: string[] };

export default function Externo() {
  const { f } = useLocalSearchParams<{ f?: string }>();
  const [tela, setTela] = useState<DoExterno>();
  const [avisos, setAvisos] = useState<string[]>([]); // os do registro, que acabou de sair
  const { erro, ocupado, agir, calado } = useAcao();
  const vez = useRef(0); // só vale a leitura mais nova
  const ler = useCallback(async () => {
    const esta = ++vez.current;
    const t = await chamar(`${API}abrir`, { frete: f });
    if (esta === vez.current) setTela(t);
  }, [f]);
  useEffect(() => void agir(ler), [agir, ler]);
  useNaVolta(() => calado(ler));

  const frete = !!f && tela?.frete?.name === f ? tela.frete : undefined;
  if (erro === FECHADO) return <Tela estreita><Titulo>Frete externo</Titulo><Aviso texto={erro} /></Tela>;
  return (
    <Tela estreita={!f}>
      <Titulo>Frete externo</Titulo>
      <Aviso texto={erro} />
      {!erro && (f ? !frete : !tela) && <Carregando oque="Abrindo o Frete externo">{f ? <OssoPlaca><OssoDados n={5} /></OssoPlaca> : <OssoPlaca><OssoCampos n={4} /></OssoPlaca>}</Carregando>}
      {!tela && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />}
      {!!tela && !f && <Registrar veiculos={tela.veiculos} registrou={(novo, lista) => { setAvisos(lista); router.setParams({ f: novo }); }} />}
      {avisos.map((a) => <Aviso key={a} tom="aviso" texto={a} />)}
      {!!frete && <Registrado frete={frete} ler={ler} />}
    </Tela>
  );
}

function Registrado({ frete: x, ler }: { frete: NonNullable<DoExterno['frete']>; ler: () => Promise<unknown> }) {
  const vale = x.situacao !== 'Cancelado';
  const [preenchendo, setPreenchendo] = useState(false); // com um formulário do CIOT aberto, o botão principal é o dele
  return (
    <Duas>
      <Coluna>
        <Placa viva titulo={x.rota} fala={`${x.rota}. Valor combinado: ${real(x.valor)}. ${pagamento(x)}`}>
          <View>
            <Texto viva apoio>Valor combinado</Texto>
            <Valor viva>{real(x.valor)}</Valor>
          </View>
          <SeloDoFrete situacao={x.situacao} />
          <Texto viva>{pagamento(x)}</Texto>
        </Placa>
        {x.piso > x.valor && <Aviso tom="aviso" texto={`Abaixo do piso da ANTT, que é ${real(x.piso)} para esta rota e este caminhão. O app só avisa.`} />}
        <Placa titulo="Quem contratou">
          <Dados linhas={[['Nome', x.contratante_nome], ['CPF ou CNPJ', documento(x.contratante_documento)]]} />
        </Placa>
        <Divisao linhas={x.divisao ?? []} paradas={x.paradas ?? []} />
        {vale && <BotaoLink secundario={!!x.faltam.length || preenchendo} href={{ pathname: '/frete/viagem', params: { f: x.name } }} texto="Abrir a Viagem" icone="route" />}
        <View style={e.entre}>
          {vale && <LinkTexto href="/frete/pagamentos" texto="Marcar o que recebi" />}
          {x.situacao !== 'Concluído' && <LinkTexto href={{ pathname: '/frete/cancelar', params: { f: x.name } }} texto={x.situacao.startsWith('Cancel') ? 'Ver o cancelamento' : 'Cancelar o Frete'} />}
        </View>
      </Coluna>
      {vale && <Coluna><CiotDoFrete frete={x.name} carga="" recarregar={ler} aoAbrir={setPreenchendo} /></Coluna>}
    </Duas>
  );
}

const MAX_REBOQUES = 3;

function Registrar({ veiculos, registrou }: { veiculos: Veiculo[]; registrou: (frete: string, avisos: string[]) => void }) {
  const tracoes = veiculos.filter((v) => v.tipo === 'Tração');
  const doTipo = (tipo: string) => Object.fromEntries(veiculos.filter((v) => v.tipo === tipo).map((v) => [v.name, tipo === 'Reboque' ? `Reboque ${br.placa(v.placa)}` : br.placa(v.placa)]));
  const [coletas, setColetas] = useState<Parada[]>([parada('Coleta')]);
  const [entregas, setEntregas] = useState<Parada[]>([parada('Entrega')]);
  const [pesos, setPesos] = useState<Record<string, string>>({}); // com várias Paradas (#115), como em Publicar Carga
  const [ajustes, setAjustes] = useState<Ajustes>({});
  const [conta, setConta] = useState<Conta>();
  const [x, setX] = useState({
    nome: '', documento: '', ciot: '', tipo_carga: 'Carga Geral', produto: '', ncm: '', peso_kg: '', valor: '', quem_paga: 'Remetente', forma_de_pagamento: 'PIX', prazo_dias_uteis: '',
    veiculo: '',
  });
  const veiculo = x.veiculo || tracoes[0]?.name || ''; // o caminhão cadastrado agora, na volta para cá, já serve
  const [reboques, setReboques] = useState<string[]>([]);
  const { erro, ocupado, agir } = useAcao();
  const campo = (rotulo: string, chave: keyof typeof x, extra = {}) => <Campo e={botoes} rotulo={rotulo} valor={x[chave]} mudar={(v) => setX({ ...x, [chave]: v })} {...extra} />;
  // Outra Parada muda a ordem das linhas: a conta e os ajustes de antes não valem mais.
  useEffect(() => {
    setConta(undefined);
    setAjustes({});
  }, [coletas.length, entregas.length]);
  const todas = [...coletas, ...entregas];
  const varias = todas.length > 2;
  const dados = {
    ...x, veiculo, reboques, paradas: doServidor(todas), peso_kg: varias ? 0 : dinheiro(x.peso_kg), valor: dinheiro(x.valor), prazo_dias_uteis: x.prazo_dias_uteis || 0,
    ...(varias ? { divisao: comPeso(osPares(coletas.length, entregas.length), pesos, ajustes) } : {}),
  };
  const de = JSON.stringify(dados);
  const conferir = () => agir(async () => setConta({ ...(await chamar(`${API}registrar`, { ...dados, conferir: 1 })), de }));
  const registrar = () => agir(async () => {
    const r = await chamar(`${API}registrar`, dados);
    registrou(r.frete.name, r.avisos);
  });
  return (
    <>
      <Texto>Para o Frete que você fechou fora do app. Ele entra na sua agenda, na Viagem e no resumo do mês. Quem contratou não recebe nada do app. Para só emitir, use Criar nota.</Texto>
      <Placa titulo="Quem contratou">
        {campo('Nome de quem contratou', 'nome')}
        {campo('CPF ou CNPJ de quem contratou', 'documento', { formato: 'documento' })}
        {campo('Número do CIOT (12 números), se já tiver', 'ciot', { keyboardType: 'number-pad' })}
      </Placa>
      <Placa titulo={coletas.length > 1 ? 'Coletas' : 'Coleta'}><AsParadas naPlaca tipo="Coleta" lista={coletas} mudar={setColetas} /></Placa>
      <Placa titulo={entregas.length > 1 ? 'Entregas' : 'Entrega'}><AsParadas naPlaca tipo="Entrega" lista={entregas} mudar={setEntregas} /></Placa>
      <Placa titulo="A carga">
        <Escolha e={daEscolha} rotulo="Tipo de carga" opcoes={TIPOS} valor={x.tipo_carga} mudar={(tipo_carga) => setX({ ...x, tipo_carga })} />
        {campo('Produto', 'produto')}
        {campo('NCM (se souber)', 'ncm', { keyboardType: 'number-pad' })}
        {varias ? <PesoDasEntregas coletas={coletas.length} entregas={entregas.length} pesos={pesos} mudar={setPesos} /> : campo('Peso (kg)', 'peso_kg', { formato: 'numero' })}
      </Placa>
      <Placa titulo="Caminhão">
        {!tracoes.length && (
          <Aviso tom="aviso" texto="Cadastre o caminhão antes de registrar o Frete.">
            <LinkTexto href="/documentos?ver=caminhao" texto="Cadastrar o caminhão" />
          </Aviso>
        )}
        {tracoes.length > 1 ? <Escolha e={daEscolha} rotulo="Caminhão" opcoes={doTipo('Tração')} valor={veiculo} mudar={(novo) => setX({ ...x, veiculo: novo })} /> : !!tracoes[0] && <Texto>{br.placa(tracoes[0].placa)}</Texto>}
        {Object.entries(doTipo('Reboque')).map(([codigo, nome]) => (
          <Marcar key={codigo} texto={nome} marcado={reboques.includes(codigo)} mudar={(sim) => setReboques(sim ? [...reboques, codigo].slice(0, MAX_REBOQUES) : reboques.filter((r) => r !== codigo))} />
        ))}
      </Placa>
      <Placa titulo="Valor e pagamento">
        {campo('Valor do frete (R$)', 'valor', { formato: 'dinheiro' })}
        <Escolha e={daEscolha} rotulo="Quem paga" opcoes={QUEM_PAGA} valor={x.quem_paga} mudar={(quem_paga) => setX({ ...x, quem_paga })} />
        <Escolha e={daEscolha} rotulo="Forma de pagamento" opcoes={FORMAS} valor={x.forma_de_pagamento} mudar={(forma_de_pagamento) => setX({ ...x, forma_de_pagamento })} />
        {campo('Prazo do pagamento, em dias úteis depois da entrega', 'prazo_dias_uteis', { keyboardType: 'number-pad' })}
      </Placa>
      {!!conta && conta.de !== de && <Aviso tom="aviso" texto="Algo mudou depois desta conta. Confira a divisão de novo." />}
      {!!conta && <Divisao linhas={conta.divisao} paradas={todas} ajustes={ajustes} mudar={setAjustes} />}
      {conta?.de === de && conta.avisos.map((a) => <Aviso key={a} tom="aviso" texto={a} />)}
      <Aviso texto={erro} />
      {varias && conta?.de !== de ? (
        <Botao e={botoes} icone="banknote" texto="Conferir a divisão do valor" ocupado={ocupado} acao={conferir} />
      ) : (
        <Botao e={botoes} texto="Registrar o Frete externo" ocupado={ocupado} acao={registrar} />
      )}
    </>
  );
}
