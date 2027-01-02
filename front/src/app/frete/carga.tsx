import { useLocalSearchParams } from 'expo-router';
import { Fragment, useCallback, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, Osso, OssoDados, OssoPlaca, OssoTrajeto } from '../../carregando';
import { Botao, Campo, useAcao } from '../../componentes';
import { Contratante, Contratado } from '../../contratar';
import { dinheiro } from '../../dinheiro';
import { Divisao, doAjuste, osAjustes, type Ajustes } from '../../divisao';
import { avisoDoFuso, DISTANCIA_DE_TESTE, doAnuncio, FECHADO, PARCIAL, POR_PERIODO, quando, quilometros, quilos, real, toneladas, type Detalhe } from '../../frete';
import { Denunciar } from '../../moderacao';
import { Ouvir } from '../../ouvir';
import { Aviso, botoes, Coluna, Dados, Duas, e, Lista, Placa, SeloDoFrete, Tela, Texto, Titulo, Trajeto, useLargo, Valor, Voltar } from '../../pecas';
import { NoMapa } from '../../ponto-da-parada';
import { useAoVoltar } from '../../reler';
import { falaDaVolta, linhasDoPiso } from '../../volta-vazia';
import { RetirarRepasse } from '../../repasse';
import { porque } from '../../mensagem';
import * as br from '../../formatos';
import { SeloDeTeste } from '../../de-teste';

/** Detalhe da Carga (#93, #127): o valor e a rota primeiro, depois onde fica cada Parada e o que decidir. A Empresa dona muda o valor. */
export default function CargaDoFrete() {
  const { c } = useLocalSearchParams<{ c?: string }>();
  const [carga, setCarga] = useState<Detalhe>();
  const [valor, setValor] = useState('');
  const [ajustes, setAjustes] = useState<Ajustes>({}); // da divisão entre as entregas (#115)
  const [erro, setErro] = useState('');

  const largo = useLargo();

  const vista = useRef<Detalhe>(undefined);
  const vez = useRef(0); // uma leitura velha não passa por cima da nova nem do valor que acabou de mudar
  /** `volta`: o ajuste que a pessoa está digitando fica; o que ela não tocou acompanha o servidor, para não regravar o velho. */
  const mostrar = useCallback((lida: Detalhe, volta = false) => {
    const antes = osAjustes((vista.current?.name === lida.name && vista.current.divisao) || []);
    vista.current = lida;
    setCarga(lida);
    setAjustes((atuais) => (volta && JSON.stringify(atuais) !== JSON.stringify(antes) ? atuais : osAjustes(lida.divisao ?? [])));
  }, []);
  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const lida: Detalhe = await chamar(`rota.frete.carga.ler?carga=${encodeURIComponent(c ?? '')}`);
      if (minha !== vez.current) return;
      setErro('');
      mostrar(lida, true);
    } catch (motivo) {
      if (minha === vez.current) setErro(porque(motivo));
    }
  }, [c, mostrar]);
  useAoVoltar(ler);

  async function mudarValor() {
    setErro('');
    try {
      const divisao = carga?.divisao?.length ? { divisao: doAjuste(carga.divisao, ajustes) } : {};
      const mudada: Detalhe = await chamar('rota.frete.carga.mudar_valor', { carga: c, valor: dinheiro(valor) || (carga?.divisao?.length ? carga.valor : ''), ...divisao });
      vez.current++;
      mostrar(mudada);
      setValor('');
    } catch (motivo) {
      setErro(porque(motivo));
    }
  }

  const mudaOValor = !!carga?.minha && !carga.retirada && carga.modalidade !== POR_PERIODO && ['Publicada', 'Pausada', PARCIAL].includes(carga.situacao);
  const voltar = <Voltar href={carga?.minha ? '/frete/minhas' : '/frete/mural'} texto={carga?.minha ? 'Voltar a Minhas Cargas' : 'Voltar ao Mural'} />;
  if (!carga)
    return (
      <Tela>
        {erro !== FECHADO && voltar}
        <Titulo>Carga</Titulo>
        <Aviso texto={erro} />
        {!erro && <Carregando oque="Abrindo a Carga"><OssoPlaca><Osso l="56%" a={50} /><OssoTrajeto /></OssoPlaca><OssoPlaca><OssoDados n={5} /></OssoPlaca></Carregando>}
        {!!erro && erro !== FECHADO && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={() => { setErro(''); void ler(); }} />}
      </Tela>
    );
  const [anuncio, imposto] = doAnuncio(carga);
  const coleta = carga.paradas[0];
  const entrega = carga.paradas.at(-1);
  const folga = carga.valor - carga.piso;
  const aberta = ['Publicada', PARCIAL].includes(carga.situacao);
  const fala = `${aberta ? '' : `Situação: ${carga.situacao}. `}${carga.valor_anuncio}. ${carga.origem} para ${carga.destino}. ${toneladas(carga.peso_kg)} de ${carga.produto}. Coleta até ${quando(carga.coleta_fim)}.`;
  // No celular, quem vai decidir lê o piso e o pagamento antes do botão. As chaves guardam o que foi marcado quando a tela gira.
  const decisao = !carga.minha && <Contratado key="decisao" carga={carga} recarregar={ler} />;
  const contas = (
    <Fragment key="contas">
      {aberta && <SeloDeTeste teste={carga.teste} />}
      <Placa titulo={folga > 0 ? 'Está acima do piso' : folga === 0 ? 'Está no piso' : 'Está abaixo do piso'}>
        <Dados linhas={[['Esta Carga', real(carga.valor)], ...linhasDoPiso(carga.piso, carga), ...(folga > 0 ? [['Acima do piso', real(folga)] as [string, string]] : []), ['Distância', quilometros(carga.distancia_km)]]} />
        {!!falaDaVolta(carga) && <Texto apoio>{falaDaVolta(carga)}</Texto>}
        {!!carga.distancia_de_teste && <Aviso tom="aviso" texto={DISTANCIA_DE_TESTE} />}
        {(carga.caminhoes ?? 1) > 1 && <Texto apoio>{`${carga.caminhoes} caminhões. O peso, o valor e o piso são de cada um.`}</Texto>}
        {!!carga.aceita_dividir && <Texto apoio>Divide o caminhão com a carga de mais uma Empresa. O piso da ANTT se confere na viagem inteira.</Texto>}
      </Placa>
      <Placa titulo="Pagamento">
        <Dados linhas={[['Forma', carga.forma_de_pagamento], ['Prazo', carga.prazo_dias_uteis ? `Até ${carga.prazo_dias_uteis} dias úteis` : 'À vista'], ['Adiantamento', carga.adiantamento ? real(carga.adiantamento) : 'Sem adiantamento'], ['Quem paga o frete', carga.quem_paga]]} />
        {!!carga.estadia && (
          <Texto apoio>{`Estadia. Acima de ${carga.estadia.carencia_horas} horas parado na coleta ou na entrega: ${real(carga.estadia.valor_tonelada_hora)} por hora e por tonelada que o veículo pode levar${carga.estadia.desconto_horas ? `, menos ${carga.estadia.desconto_horas} horas` : ''}.`}</Texto>
        )}
        <Texto apoio>Se a Empresa cancelar com a carga já na estrada, ela paga o trecho feito e também a volta ou o novo destino.</Texto>
      </Placa>
    </Fragment>
  );
  return (
    <Tela>
      {voltar}
      <Titulo>{`${carga.origem} para ${carga.destino}`}</Titulo>
      <Aviso texto={erro} />
      <Duas>
        <Coluna>
          <Placa viva>
            <View style={e.comOuvir}>
              <View style={e.encolhe}>
                <Valor viva>{anuncio}</Valor>
                <Texto viva apoio>{imposto}</Texto>
              </View>
              <Ouvir texto={fala} />
            </View>
            <SeloDoFrete situacao={carga.situacao} />
            <Trajeto viva de={{ nome: `Coleta em ${carga.origem}`, sub: `De ${quando(carga.coleta_inicio)} até ${quando(carga.coleta_fim)}` }} para={{ nome: `Entrega em ${carga.destino}`, sub: entrega && entrega !== coleta ? `Até ${quando(entrega.janela_fim)}` : undefined }} />
          </Placa>
          {!!carga.prioridade_ate && <Aviso tom="info" texto={`Pela sua Entidade, você vê esta Carga antes: ela abre para todos em ${quando(carga.prioridade_ate)}. A Empresa não fica sabendo que você é membro.`} />}
          <Aviso tom="aviso" texto={carga.motivo_da_pausa ?? ''} />
          {!!carga.devolucao && <Aviso tom="info" titulo="Devolução" texto="A carga foi recusada na entrega, e este Frete a leva de volta. Quem leva pergunta ao contador qual Nota acompanha a volta antes de emitir o CT-e." />}
          {!!carga.transbordo && <Aviso tom="info" titulo="Transbordo" texto="A carga vem de outro caminhão, que parou na estrada. Quem leva pergunta ao contador se é redespacho antes de emitir o CT-e." />}
          {/* A chave recarrega a parte de baixo quando o valor muda: o total e o piso de cada um mudam junto. */}
          {carga.minha && <Contratante key={carga.valor} carga={carga} recarregar={ler} />}
          {!!carga.paradas.length && (
            <Placa titulo="Paradas">
              {!!avisoDoFuso(carga.paradas.map((p) => p.uf)) && <Texto apoio>{avisoDoFuso(carga.paradas.map((p) => p.uf))}</Texto>}
              <Lista>
                {carga.paradas.map((p) => (
                  <View key={p.ordem}>
                    <Text style={e.forte}>{`${p.ordem}. ${p.tipo} em ${p.municipio}/${p.uf}`}</Text>
                    <Text style={e.apoio}>{`${p.endereco}. CEP ${br.cep(p.cep)}.`}</Text>
                    <Text style={e.apoio}>{`Janela de ${quando(p.janela_inicio)} até ${quando(p.janela_fim)}. ${p.tem_internet ? 'Tem internet no local.' : 'Sem internet no local.'}`}</Text>
                    {p.latitude !== undefined && p.longitude !== undefined && (
                      <NoMapa ponto={{ latitude: p.latitude, longitude: p.longitude }} rotulo={`Abrir no mapa o local da ${p.tipo.toLowerCase()}`}
                        nome={carga.paradas.filter((x) => x.tipo === p.tipo).length > 1 ? `Abrir no mapa o local da ${p.tipo.toLowerCase()} em ${p.municipio}/${p.uf}, Parada ${p.ordem}` : undefined} />
                    )}
                  </View>
                ))}
              </Lista>
            </Placa>
          )}
          <Divisao linhas={carga.divisao ?? []} paradas={carga.paradas} ajustes={ajustes} mudar={mudaOValor ? setAjustes : undefined} />
        </Coluna>
        <Coluna estreita>
          {!largo && !carga.minha && aberta ? [contas, decisao] : [decisao, !carga.minha && contas]}
          {mudaOValor && (
            <Placa titulo="Mudar o valor">
              <Campo e={botoes} rotulo="Novo valor do frete (R$)" formato="dinheiro" valor={valor} mudar={setValor} />
              <Botao e={botoes} secundario texto={carga.divisao?.length ? 'Salvar o valor e a divisão' : 'Mudar o valor'} acao={mudarValor} />
            </Placa>
          )}
          {!!carga.minha && !carga.repasse_do_frete && ['Publicada', 'Pausada', PARCIAL].includes(carga.situacao) && <TirarDoMural carga={carga} depois={ler} />}
          {!!carga.repasse_do_frete && <Placa titulo="Repasse"><View><RetirarRepasse carga={carga} depois={ler} /></View></Placa>}
          {carga.minha && contas}
          <Placa titulo="Carga e caminhão">
            <Dados linhas={[['Carga', carga.produto], ['Tipo', carga.tipo_carga], ['Peso', quilos(carga.peso_kg)], ['NCM', carga.ncm], ['Veículo exigido', carga.veiculo_exigido], ['Eixos', String(carga.eixos)], ['Seguro próprio da carga', carga.seguro_proprio ? `Sim${carga.seguro_apolice ? `, apólice ${carga.seguro_apolice}` : ''}` : 'Não']]} />
          </Placa>
          <Placa titulo="Anúncio">
            <Dados linhas={[['Empresa', carga.empresa_nome], ['Modalidade', carga.modalidade]]} />
            {!carga.minha && <View><Denunciar carga={carga.name} /></View>}
          </Placa>
        </Coluna>
      </Duas>
    </Tela>
  );
}

/** A Carga errada, repetida ou que não vai mais: a Empresa a tira do app, e o que já foi fechado segue. */
function TirarDoMural({ carga, depois }: { carga: Detalhe; depois: () => Promise<unknown> }) {
  const [confirmando, setConfirmando] = useState(false);
  const { erro, ocupado, agir } = useAcao();
  const tirar = () => agir(async () => {
    await chamar('rota.frete.cancelamento.cancelar_carga', { carga: carga.name });
    await depois();
  });
  return (
    <Placa titulo="Cancelar a Carga">
      {!confirmando && <Botao e={botoes} secundario texto="Cancelar a Carga" ocupado={ocupado} acao={() => setConfirmando(true)} />}
      {confirmando && (
        <>
          <Text role="alert" style={e.forte}>{`${carga.situacao === PARCIAL ? 'Os caminhões já fechados seguem. Os que faltam não serão mais procurados' : 'Ela sai do app, e quem se candidatou ou foi convidado é avisado'}. Não dá para desfazer. Quer mesmo cancelar?`}</Text>
          <Botao e={botoes} texto="Sim, cancelar a Carga" ocupado={ocupado} acao={tirar} />
          <Botao e={botoes} secundario texto="Voltar" ocupado={ocupado} acao={() => setConfirmando(false)} />
        </>
      )}
      <Aviso texto={erro} />
    </Placa>
  );
}
