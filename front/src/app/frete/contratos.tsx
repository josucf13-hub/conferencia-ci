import { useCallback, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, OssoDados, OssoPlaca } from '../../carregando';
import { Botao, Campo, Escolha, useAcao } from '../../componentes';
import { dinheiro } from '../../dinheiro';
import { asPlacas, dia, FECHADO, horaParada, quando, real, type Contrato, type Veiculo } from '../../frete';
import { FORMAS } from '../../parada';
import { Aviso, botoes, Coluna, Dados, daEscolha, Duas, e, LinkTexto, Lista, Marcar, Placa, Recolhido, Selo, Tela, Texto, Titulo, Vazio, type Tom } from '../../pecas';
import { useAoVoltar } from '../../reler';
import { porque } from '../../mensagem';
import { CampoData } from '../../data';
import * as br from '../../formatos';

const API = 'rota.frete.periodo.';
const ROTA = { municipio_origem: '', uf_origem: '', municipio_destino: '', uf_destino: '', valor: '' };
const VAZIA = {
  documento: '', inicio: '', fim: '', eixos: '', veiculo_exigido: '', preco_por: 'Km', valor_km: '', adiantamento: '', prazo_dias_uteis: '', forma_de_pagamento: 'PIX',
};
const TOM: Record<Contrato['situacao'], Tom> = { Proposto: 'aviso', Ativo: 'ok', Encerrado: 'neutro' };
const POR_ROTA = 'Com várias Paradas, vale o preço da rota da primeira coleta até a última entrega. Parada no meio não soma preço, e o valor nunca fica abaixo do piso da ANTT do caminho todo.';
const MAXIMO_DE_REBOQUES = 3;
type Tudo = { contratos: Contrato[]; veiculos: Veiculo[]; pode_propor: boolean };

const daEmpresa = (x: Contrato) => x.lado === 'Contratante';
/** O que espera por quem está olhando: a proposta, para quem leva; o pedido de troca, para a Empresa. */
const espera = (x: Contrato) => (daEmpresa(x) ? x.ativo && !!x.troca_placas : x.situacao === 'Proposto');

/** Contratos por período (#116, #127): a Empresa propõe, quem leva aceita com um caminhão, e os dois encerram ou trocam. */
export default function Contratos() {
  const [tela, setTela] = useState<Tudo>();
  const [erro, setErro] = useState('');
  const vez = useRef(0); // só vale a última leitura: a de antes pode chegar depois
  const ler = useCallback(async () => {
    const minha = ++vez.current;
    const [lida, motivo] = await chamar(`${API}meus`).then((t: Tudo) => [t, ''] as const, (falha: Error) => [undefined, porque(falha)] as const);
    if (minha !== vez.current) return;
    if (lida) setTela(lida);
    setErro(motivo);
  }, []);
  useAoVoltar(ler);

  if (erro === FECHADO) return <Tela><Titulo>Contratos por período</Titulo><Aviso texto={erro} /></Tela>;
  const contratos = tela?.contratos ?? [];
  const encerrados = contratos.filter((x) => x.situacao === 'Encerrado');
  const pedem = contratos.filter(espera);
  const andam = contratos.filter((x) => !espera(x) && x.situacao !== 'Encerrado');
  const lista = (quais: Contrato[]) => quais.map((x) => <UmContrato key={x.name} x={x} veiculos={tela!.veiculos} ler={ler} principal={x === pedem[0]} />);
  const osContratos = (
    <>
      {!!tela && !contratos.length && (
        <Vazio titulo="Você ainda não tem nenhum contrato por período" texto={tela.pode_propor ? 'Proponha o primeiro com o CPF ou CNPJ de quem vai levar.' : 'Quando uma Empresa quiser reservar um caminhão seu, a proposta aparece aqui.'} />
      )}
      {lista(pedem)}
      {lista(andam)}
      {!!encerrados.length && <Recolhido nivel={2} titulo={`Encerrados (${encerrados.length})`}>{lista(encerrados)}</Recolhido>}
    </>
  );
  return (
    <Tela>
      <Titulo>Contratos por período</Titulo>
      <Texto apoio>Um caminhão reservado para uma Empresa por um período, com o preço combinado por km ou por rota.</Texto>
      <Aviso texto={erro} />
      {!tela && !erro && <Carregando oque="Buscando os seus contratos"><OssoPlaca><OssoDados n={4} /></OssoPlaca></Carregando>}
      {!tela && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={ler} />}
      {tela?.pode_propor ? (
        <Duas>
          <Coluna>{osContratos}</Coluna>
          <Coluna estreita><Propor ler={ler} aberto={!contratos.length} principal={!pedem.length} /></Coluna>
        </Duas>
      ) : osContratos}
    </Tela>
  );
}

type Acoes = { ler: () => Promise<void>; principal: boolean };

/** `principal`: o botão cheio da tela é o deste contrato. */
function UmContrato({ x, veiculos, ler, principal }: Acoes & { x: Contrato; veiculos: Veiculo[] }) {
  const { erro, ocupado, agir } = useAcao(); // a recusa fica no contrato em que se tocou
  const [trocando, setTrocando] = useState(false);
  const [confirmando, setConfirmando] = useState(false);
  const fazer = (metodo: string, dados = {}) =>
    agir(async () => {
      await chamar(`${API}${metodo}`, { contrato: x.name, ...dados });
      setTrocando(false);
      setConfirmando(false);
      await ler();
    });
  const empresa = daEmpresa(x);
  const outro = empresa ? x.contratado.nome : x.contratante_nome;
  const proposta = x.situacao === 'Proposto';
  const quem = `com ${outro} de ${dia(x.inicio)} a ${dia(x.fim)}`; // a mesma dupla pode ter mais de um contrato
  const nome = (texto: string) => `${texto}, contrato ${quem}`;
  const termos = <Lista>{x.termos.map((t) => <Texto key={t}>{t}</Texto>)}</Lista>;
  const linhas: [string, string][] = [
    ['Período', `${dia(x.inicio)} a ${dia(x.fim)}`],
    ...(x.aviso_de ? [['Encerrado antes, vale até', quando(x.termina_em)] as [string, string]] : []),
    ['Caminhão', x.placas ? `${asPlacas(x.placas)} (${x.eixos} eixos)` : `${x.veiculo_exigido}, ${x.eixos_pedidos} eixos`],
    ...(x.preco_por === 'Km' ? [['Preço por km', real(x.valor_km)] as [string, string]] : []),
    ...x.rotas.map((r) => [`${r.municipio_origem}/${r.uf_origem} para ${r.municipio_destino}/${r.uf_destino}`, real(r.valor)] as [string, string]),
    ['Pagamento de cada Viagem', `${x.forma_de_pagamento}, ${x.prazo_dias_uteis ? `até ${x.prazo_dias_uteis} dias úteis` : 'à vista'}`],
    ['Adiantamento', `${x.adiantamento.toLocaleString('pt-BR')}% do valor`],
  ];
  return (
    <View role="article" aria-label={`Contrato ${quem}`}>
      <Placa titulo={outro} ouvir={outro} fala={proposta ? `Proposta de contrato ${quem}. ${linhas.map((l) => l.join(': ')).join('. ')}. ${x.preco_por === 'Rota' ? `${POR_ROTA} ` : ''}O que vale no contrato: ${x.termos.join(' ')}` : undefined} ao_lado={<Selo texto={x.situacao} tom={TOM[x.situacao]} />}>
        {/* Com o Ouvir no lugar do selo, a situação vai embaixo. */}
        {proposta && <Selo texto={x.situacao} tom={TOM[x.situacao]} />}
        {!!x.motivo && <Texto>{`${x.motivo}.`}</Texto>}
        {proposta && <Aviso tom={empresa ? 'info' : 'aviso'} texto={empresa ? `Proposta enviada. Falta ${outro} responder.` : 'A Empresa quer reservar um caminhão seu. Leia o que vale no contrato e responda.'} />}
        <Dados linhas={linhas} />
        {x.preco_por === 'Rota' && <Texto apoio>{POR_ROTA}</Texto>}
        {!!x.parado && <Texto apoio>{horaParada(x.parado)}</Texto>}

        {/* A proposta mostra os termos inteiros antes do aceite; no contrato em vigor, eles ficam a um toque. */}
        {proposta && <><Text role="heading" aria-level={3} style={e.forte}>O que vale no contrato</Text>{termos}</>}
        {x.situacao === 'Ativo' && <Recolhido nivel={3} titulo={`O que vale no contrato ${quem}`}>{termos}</Recolhido>}

        {proposta && !empresa && <EscolherCaminhao texto="Aceitar o contrato" nome={nome('Aceitar o contrato')} veiculos={veiculos} acao={(c) => fazer('aceitar', c)} ocupado={ocupado} secundario={!principal} />}
        {proposta && <Botao secundario e={botoes} texto={empresa ? 'Retirar a proposta' : 'Recusar a proposta'} nome={nome(empresa ? 'Retirar a proposta' : 'Recusar a proposta')} acao={() => fazer('encerrar', { situacao: x.situacao })} ocupado={ocupado} />}

        {!!x.troca_placas && (
          <>
            <Aviso tom={empresa ? 'aviso' : 'info'} texto={`${empresa ? `${outro} quer` : 'Você pediu para'} trocar o caminhão por ${asPlacas(x.troca_placas)} (${x.troca_eixos} eixos).${empresa ? '' : ' Falta a Empresa aceitar.'}`} />
            {!!x.troca_parado && <Texto apoio>{horaParada(x.troca_parado)}</Texto>}
            {x.ativo && empresa && <Botao e={botoes} secundario={!principal} texto="Aceitar a troca" nome={nome('Aceitar a troca')} acao={() => fazer('responder_troca', { placas: x.troca_placas, aceita: 1 })} ocupado={ocupado} />}
            {x.ativo && empresa && <Botao secundario e={botoes} texto="Não aceitar a troca" nome={nome('Não aceitar a troca')} acao={() => fazer('responder_troca', { placas: x.troca_placas, aceita: 0 })} ocupado={ocupado} />}
          </>
        )}

        {!!x.fretes.length && (
          <View>
            <Text role="heading" aria-level={3} style={e.forte}>Fretes deste contrato</Text>
            <Lista>
              {x.fretes.map((f) => {
                const frete = `Frete de ${dia(f.contratado_em)}: ${real(f.valor)}, ${f.situacao.toLowerCase()}`;
                return <LinkTexto key={f.name} href={{ pathname: '/frete/carga', params: { c: f.carga } }} texto={frete} nome={`${frete}, no contrato ${quem}`} />;
              })}
            </Lista>
          </View>
        )}
        {x.ativo && empresa && <LinkTexto href={{ pathname: '/frete/publicar', params: { contrato: x.name } }} texto="Publicar uma Carga neste contrato" nome={`Publicar uma Carga neste contrato, ${quem}`} />}
        {x.ativo && !empresa && !trocando && <Botao secundario e={botoes} texto="Pedir para trocar o caminhão" nome={nome('Pedir para trocar o caminhão')} acao={() => setTrocando(true)} ocupado={ocupado} />}
        {x.ativo && !empresa && trocando && <EscolherCaminhao texto="Pedir a troca" nome={nome('Pedir a troca')} veiculos={veiculos} acao={(c) => fazer('pedir_troca', c)} ocupado={ocupado} secundario />}
        {x.ativo && !x.aviso_de && !confirmando && <Botao secundario e={botoes} texto="Encerrar antes do fim" nome={nome('Encerrar antes do fim')} acao={() => setConfirmando(true)} ocupado={ocupado} />}
        {confirmando && (
          <Aviso tom="aviso" titulo="Encerrar antes do fim?" texto={`O contrato termina ${x.aviso_dias === 1 ? '1 dia' : `${x.aviso_dias} dias`} depois do aviso, sem multa. Os Fretes já fechados vão até o fim. Não dá para desfazer.`}>
            <View style={{ gap: 8, paddingTop: 8 }}>
              <Botao secundario e={botoes} texto="Dar o aviso e encerrar" nome={nome('Dar o aviso e encerrar')} acao={() => fazer('encerrar', { situacao: x.situacao })} ocupado={ocupado} />
              <Botao secundario e={botoes} texto="Voltar" nome={nome('Voltar')} acao={() => setConfirmando(false)} ocupado={ocupado} />
            </View>
          </Aviso>
        )}
        <Aviso texto={erro} />
      </Placa>
    </View>
  );
}

type DoCaminhao = { texto: string; nome: string; veiculos: Veiculo[]; acao: (c: { veiculo: string; reboques: string[] }) => void; ocupado: boolean; secundario: boolean };
function EscolherCaminhao({ texto, nome, veiculos, acao, ocupado, secundario }: DoCaminhao) {
  const tracoes = veiculos.filter((v) => v.tipo === 'Tração');
  const [escolhido, setVeiculo] = useState('');
  const [reboques, setReboques] = useState<string[]>([]);
  const veiculo = escolhido || (tracoes.length === 1 ? tracoes[0].name : '');
  const marcar = (reboque: string, sim: boolean) => setReboques(sim ? [...reboques, reboque].slice(0, MAXIMO_DE_REBOQUES) : reboques.filter((r) => r !== reboque));
  return (
    <>
      {tracoes.length > 1 && <Escolha e={daEscolha} rotulo="Caminhão" opcoes={Object.fromEntries(tracoes.map((v) => [v.name, br.placa(v.placa)]))} valor={veiculo} mudar={setVeiculo} />}
      {tracoes.length === 1 && <Dados linhas={[['Seu caminhão', br.placa(tracoes[0].placa)]]} />}
      <View>{veiculos.filter((v) => v.tipo === 'Reboque').map((v) => <Marcar key={v.name} texto={`Reboque ${br.placa(v.placa)}`} marcado={reboques.includes(v.name)} mudar={(sim) => marcar(v.name, sim)} />)}</View>
      <Botao e={botoes} secundario={secundario} texto={texto} nome={nome} acao={() => acao({ veiculo, reboques })} ocupado={ocupado} />
    </>
  );
}

function Propor({ ler, aberto, principal }: Acoes & { aberto: boolean }) {
  const { erro, ocupado, agir } = useAcao();
  const [x, setX] = useState(VAZIA);
  const [rotas, setRotas] = useState([ROTA]);
  const [recado, setRecado] = useState('');
  const campo = (rotulo: string, chave: keyof typeof VAZIA, extra = {}) => <Campo e={botoes} rotulo={rotulo} valor={x[chave]} mudar={(v) => setX({ ...x, [chave]: v })} {...extra} />;
  const daRota = (i: number, rotulo: string, chave: keyof typeof ROTA, extra = {}) => (
    <Campo e={botoes} rotulo={`${rotulo} (rota ${i + 1})`} valor={rotas[i][chave]} mudar={(v) => setRotas(rotas.map((r, j) => (j === i ? { ...r, [chave]: v } : r)))} {...extra} />
  );
  const propor = () =>
    agir(async () => {
      setRecado('');
      await chamar(`${API}propor`, {
        ...x, valor_km: dinheiro(x.valor_km), adiantamento: dinheiro(x.adiantamento),
        rotas: x.preco_por === 'Rota' ? rotas.map((r) => ({ ...r, valor: dinheiro(r.valor) })) : [],
      });
      setX(VAZIA);
      setRotas([ROTA]);
      setRecado('Proposta enviada. Avisamos quando vier a resposta.');
      await ler();
    });
  return (
    <Placa>
      <Aviso tom="ok" texto={recado} />
      {/* O que está digitado fica aqui fora: fechar e abrir não apaga. */}
      <Recolhido nivel={2} titulo="Propor um contrato" aberto={aberto}>
        {campo('CPF ou CNPJ de quem leva', 'documento', { formato: 'documento' })}
        <CampoData e={botoes} rotulo="Início (dd/mm/aaaa)" valor={x.inicio} mudar={(inicio) => setX({ ...x, inicio })} />
        <CampoData e={botoes} rotulo="Fim (dd/mm/aaaa)" valor={x.fim} mudar={(fim) => setX({ ...x, fim })} />
        {campo('Veículo exigido', 'veiculo_exigido')}
        {campo('Eixos do veículo', 'eixos', { keyboardType: 'number-pad' })}
        <Escolha e={daEscolha} rotulo="Preço por" opcoes={{ Km: 'Km', Rota: 'Rota' }} valor={x.preco_por} mudar={(preco_por) => setX({ ...x, preco_por })} />
        {x.preco_por === 'Km' && campo('Valor por km (R$)', 'valor_km', { formato: 'dinheiro' })}
        {x.preco_por === 'Rota' &&
          rotas.map((_r, i) => (
            <View key={i} style={{ gap: 14 }}>
              <Text role="heading" aria-level={3} style={e.forte}>{`Rota ${i + 1}`}</Text>
              {daRota(i, 'Município da coleta', 'municipio_origem')}
              {daRota(i, 'UF da coleta', 'uf_origem', { maxLength: 2, autoCapitalize: 'characters' })}
              {daRota(i, 'Município da entrega', 'municipio_destino')}
              {daRota(i, 'UF da entrega', 'uf_destino', { maxLength: 2, autoCapitalize: 'characters' })}
              {daRota(i, 'Valor da Viagem em R$', 'valor', { formato: 'dinheiro' })}
            </View>
          ))}
        {x.preco_por === 'Rota' && <Texto apoio>{POR_ROTA}</Texto>}
        {x.preco_por === 'Rota' && <Botao secundario e={botoes} icone="plus" texto="Mais uma rota" acao={() => setRotas([...rotas, ROTA])} ocupado={ocupado} />}
        <Texto apoio>Em cada Viagem vale o maior entre este preço e o piso da ANTT da rota no dia do CIOT.</Texto>
        {campo('Adiantamento (% do valor de cada Viagem)', 'adiantamento', { formato: 'percentual' })}
        <Escolha e={daEscolha} rotulo="Forma de pagamento" opcoes={FORMAS} valor={x.forma_de_pagamento} mudar={(forma_de_pagamento) => setX({ ...x, forma_de_pagamento })} />
        {campo('Prazo para pagar (dias úteis, no máximo 30)', 'prazo_dias_uteis', { keyboardType: 'number-pad' })}
        <Aviso texto={erro} />
        <Botao e={botoes} secundario={!principal} icone="send" texto="Enviar a proposta" acao={propor} ocupado={ocupado} />
      </Recolhido>
    </Placa>
  );
}
