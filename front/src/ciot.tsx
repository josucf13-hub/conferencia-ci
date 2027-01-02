import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { DaAgenda } from './agenda';
import { chamar } from './api';
import { Botao, Campo, Escolha, Marcar, Resumo, useAcao } from './componentes';
import { dinheiro } from './dinheiro';
import { CaminhaoDividido, DaDividida } from './dividida';
import { asPlacas, dia, real, type Ciot, type CiotEPedagio, type CiotPeloApp } from './frete';
import { Aviso, botoes, daEscolha, e, LinkTexto, Placa } from './pecas';
import { useNaVolta } from './reler';
import { CampoData } from './data';
import * as br from './formatos';

const API = 'rota.frete.ciot.';
const DO_APP = 'rota.frete.ciot_gerado.';
const junto = { gap: 12 };
const RELER = 5000; // a ANTT responde pela fila do servidor
export const falta = (itens: string[]) => `Falta: ${itens.join(' e ')}.`;

/** O que segura o CIOT que o app gera, para quem atribui e para quem abre o Frete (#113). */
export function DoApp({ app }: { app: CiotPeloApp }) {
  if (app.gerando) return <Text role="status" style={e.apoio}>O app pediu o CIOT à ANTT. O número aparece no Frete assim que ela responder.</Text>;
  return (
    <View style={junto}>
      <Aviso texto={app.recusado ?? ''} />
      {!app.posso && (
        <Aviso tom="aviso" texto={`Falta o CIOT, e você não tem permissão de emitir pela Transportadora. Quem precisa gerar: ${app.quem_emite.join(' ou ') || 'alguém com essa permissão'}, no Detalhe da Carga.`} />
      )}
      {!!app.faltam.length && <Aviso tom="aviso" texto={`Para o app gerar o CIOT, falta ${app.faltam.join('; ')}.`} />}
      {app.faltam.some((x) => x.includes('PIX')) && <LinkTexto href="/frete/pagamentos" texto="Informar a chave PIX" />}
    </View>
  );
}

/** Os CIOTs que não valem mais, com quem gerou, até a pessoa dizer que resolveu no parceiro. */
export function AEncerrar({ frete, ciots, entregue, cancelado, externo, depois }: { frete: string; ciots: Ciot[]; entregue?: boolean; cancelado?: boolean; externo?: boolean; depois: () => Promise<unknown> }) {
  const { erro, ocupado, agir } = useAcao();
  const digitados = ciots.filter((c) => !c.referencia);
  if (!ciots.length) return null;
  return (
    <View style={junto}>
      {ciots.filter((c) => c.referencia).map((c) => (
        <View key={c.referencia} style={junto}>
          <Aviso tom="aviso" texto={`CIOT ${c.numero}, do caminhão ${asPlacas(c.placas)}: a encerrar. ${c.mdfe_aberto ? 'Encerre o MDF-e na Nota, e o app encerra o CIOT junto.' : c.pendente ? 'O app já pediu à ANTT e espera a resposta.' : c.motivo ?? ''}`} />
          {!c.mdfe_aberto && !c.pendente && (
            <Botao secundario e={botoes} texto={`Encerrar na ANTT o CIOT ${c.numero}`} ocupado={ocupado}
              acao={() => agir(async () => { await chamar(`${DO_APP}encerrar`, { frete, referencia: c.referencia }); await depois(); })} />
          )}
        </View>
      ))}
      {digitados.map((c) => (
        <Aviso key={c.numero} tom="aviso" texto={`CIOT ${c.numero}, do caminhão ${asPlacas(c.placas)}: a encerrar. ${externo ? 'Avise quem contratou para cancelar ou encerrar no parceiro dele,' : entregue ? 'A entrega terminou. Encerre no seu parceiro' : cancelado ? 'O Frete foi cancelado. Encerre no seu parceiro' : 'Cancele no seu parceiro até 24 horas antes do início informado nele. Depois disso, encerre'} em até 5 dias da data de fim, ${dia(c.fim_previsto)}.`} />
      ))}
      {digitados.map((c) => (
        <Botao key={c.numero} secundario e={botoes} texto={`Já encerrei ou cancelei o CIOT ${c.numero}`} ocupado={ocupado}
          acao={() => agir(async () => { await chamar(`${API}encerrei`, { frete, numero: c.numero }); await depois(); })} />
      ))}
      <Aviso texto={erro} />
    </View>
  );
}

/** Os CIOTs do Frete cancelado antes da coleta (#108), com quem gerou. A ANTT pode recusar: aí ficam a encerrar. */
export function ACancelar({ frete, ciots, depois }: { frete: string; ciots: Ciot[]; depois: () => Promise<unknown> }) {
  const { erro, ocupado, agir } = useAcao();
  const marcar = (numero: string, recusou: 0 | 1) => agir(async () => { await chamar(`${API}cancelei`, { frete, numero, recusou }); await depois(); });
  if (!ciots.length) return null;
  return (
    <View style={junto}>
      {ciots.filter((c) => c.referencia).map((c) => (
        <Text key={c.referencia} style={e.apoio}>{`O app está cancelando na ANTT o CIOT${c.numero ? ` ${c.numero}` : ''}, do caminhão ${asPlacas(c.placas)}. ${c.motivo ?? ''}`}</Text>
      ))}
      {ciots.filter((c) => !c.referencia).map((c) => (
        <View key={c.numero} style={junto}>
          <Aviso tom="aviso" texto={`CIOT ${c.numero}, do caminhão ${asPlacas(c.placas)}: a cancelar. Cancele no seu parceiro até 24 horas antes do início informado nele.`} />
          <Botao secundario e={botoes} texto={`Já cancelei o CIOT ${c.numero}`} ocupado={ocupado} acao={() => marcar(c.numero, 0)} />
          <Botao secundario e={botoes} texto={`A ANTT recusou cancelar o CIOT ${c.numero}`} ocupado={ocupado} acao={() => marcar(c.numero, 1)} />
        </View>
      ))}
      <Aviso texto={erro} />
    </View>
  );
}

/** O que os formulários mostram antes de alguém mexer neles. */
const doCiot = (t: CiotEPedagio) => {
  const fim = t.ciot?.fim_previsto ?? t.fim_sugerido;
  return { numero: t.ciot?.numero ?? '', documento: t.ciot?.documento ?? t.documento ?? '', fim: fim ? fim.slice(0, 10) : '' };
};
const doCaminhao = (t: CiotEPedagio) => {
  const tracoes = t.veiculos.filter((v) => v.tipo === 'Tração');
  return { veiculo: tracoes.find((v) => v.name === t.veiculo)?.name ?? tracoes[0]?.name ?? '', reboques: t.reboques.filter((r) => t.veiculos.some((v) => v.name === r)) };
};
const igual = (a: object, b: object) => JSON.stringify(a) === JSON.stringify(b);

/** CIOT digitado e Vale-Pedágio (#97), dos dois lados. `sair`: o Contratado desistiu e não lê mais este Frete. */
/** `aoAbrir`: diz se há um formulário aberto aqui, que tem o botão principal da tela. */
export function CiotDoFrete({ frete, carga, recarregar, sair, aoAbrir }: { frete: string; carga: string; recarregar: () => Promise<unknown>; sair?: (recado: string) => void; aoAbrir?: (aberto: boolean) => void }) {
  const { erro, ocupado, agir, calado } = useAcao();
  const [tela, setTela] = useState<CiotEPedagio>();
  const [ciot, setCiot] = useState({ numero: '', documento: '', fim: '' });
  const [pedagio, setPedagio] = useState({ fornecedor: '', comprovante: '', valor: '' });
  const [aberto, setAberto] = useState<'ciot' | 'pedagio' | 'caminhao' | 'por_fora'>();
  const [destinatario, setDestinatario] = useState('');
  const [caminhao, setCaminhao] = useState({ veiculo: '', reboques: [] as string[] });
  const { veiculo, reboques } = caminhao;
  useEffect(() => aoAbrir?.(!!aberto), [aberto, aoAbrir]);
  const vista = useRef<CiotEPedagio>(undefined);
  const vez = useRef(0); // a leitura da volta que chega depois de guardar não vale

  const mostrar = useCallback((t: CiotEPedagio) => {
    vez.current++;
    vista.current = t;
    setTela(t);
    if (t.agenda) return; // a troca não coube: fica aberta, com o caminhão escolhido
    setAberto(undefined);
    setCiot(doCiot(t));
    setCaminhao(doCaminhao(t));
  }, []);
  /** Na volta: o que ninguém mexeu acompanha o servidor, para não regravar o velho; o que está digitado ou marcado fica. */
  const atualizar = (t: CiotEPedagio) => {
    const antes = vista.current;
    if (!antes) return mostrar(t);
    vista.current = t;
    setTela(t);
    setCiot((c) => (igual(c, doCiot(antes)) ? doCiot(t) : c));
    setCaminhao((c) => (igual(c, doCaminhao(antes)) ? doCaminhao(t) : c));
  };
  const ler = useCallback(async () => mostrar(await chamar(`${API}abrir`, { frete })), [frete, mostrar]);
  useEffect(() => {
    agir(ler);
  }, [agir, ler]);
  useNaVolta(() => calado(async () => {
    const minha = ++vez.current;
    const t: CiotEPedagio = await chamar(`${API}abrir`, { frete });
    if (minha === vez.current) atualizar(t);
  }));
  const gerando = !!tela?.gerando;
  useEffect(() => {
    if (!gerando) return;
    const reler = async () => {
      const t: CiotEPedagio = await chamar(`${API}abrir`, { frete });
      if (!t.gerando) mostrar(t); // antes disso, não mexe no que a pessoa está preenchendo
    };
    const relogio = setInterval(() => reler().catch(() => {}), RELER); // sem sinal, a próxima volta tenta de novo
    return () => clearInterval(relogio);
  }, [frete, gerando, mostrar]);
  if (!tela) return <Aviso texto={erro} />;

  // O servidor devolve a tela nova; o caminhão e o valor de cima vêm do Frete, que é lido de novo.
  const fazer = (acao: string, corpo = {}) =>
    agir(async () => {
      mostrar(await chamar(acao.includes('.') ? acao : `${API}${acao}`, { frete, ...corpo }));
      await recarregar();
    });
  const trocar = () => fazer('trocar_caminhao', { veiculo, reboques });
  const desistir = () =>
    agir(async () => {
      await chamar(`${API}desistir`, { frete });
      sair?.('Você desistiu deste Frete, sem culpa. A Carga voltou para a Empresa.');
    });
  // Abrir de novo parte sempre do que vale agora, também depois de um "Não trocar".
  const corrigirCiot = () => (setCiot(doCiot(tela)), setAberto('ciot'));
  const escolherCaminhao = () => (setCaminhao(doCaminhao(tela)), setAberto('caminhao'));
  const { placas } = tela;
  const { externo } = tela;
  const antes = tela.situacao === 'Contratado';
  const trocou = tela.troca === 'Pedida';
  const semEle = trocou ? 'Sem ele, a carga não volta a andar.' : 'Sem ele, o caminhão não sai para a coleta.';
  const d = tela.dividida;
  const digita = (antes || trocou || (!!externo && tela.situacao === 'Em execução')) && (!d || (d.gera_o_ciot && !d.aberta));
  const comPedagio = !d || (!d.aberta && !d.com_duas); // com duas cargas (#117) o pedágio vai rateado, sem Vale-Pedágio
  const empresa = tela.lado === 'Contratante' && !externo;
  const abaixo = tela.falta_para_o_piso > 0;
  const vp = tela.vale_pedagio;
  if (tela.repassado)
    return (
      <Placa titulo="CIOT e Vale-Pedágio">
        <Text style={e.apoio}>Este Frete foi repassado a um TAC. O CIOT e o Vale-Pedágio são entre a Transportadora e ele.</Text>
        <ACancelar frete={frete} ciots={tela.a_cancelar ?? []} depois={ler} />
        <AEncerrar frete={frete} ciots={tela.a_encerrar} entregue={tela.situacao === 'Concluído'} depois={ler} />
      </Placa>
    );
  return (
    <>
      {!!d && !empresa && <CaminhaoDividido key={String(d.mais_uma)} frete={frete} depois={async () => { await ler(); await recarregar(); }} />}
      <Placa titulo="CIOT e Vale-Pedágio">
      {!!d && <DaDividida d={d} empresa={empresa} pedagio={tela.pedagio} />}
      {!!tela.faltam.length && <Aviso tom="aviso" texto={falta(tela.faltam)} />}
      {abaixo && (
        <>
          <Aviso tom="aviso" texto={`O piso da ANTT agora é ${real(tela.piso)}, e o valor combinado é ${real(tela.valor)}. Faltam ${real(tela.falta_para_o_piso)}. O CIOT só sai com o complemento.`} />
          {empresa && <Botao e={botoes} texto={`Completar para ${real(tela.piso)}`} acao={() => fazer('completar', { valor: tela.piso })} ocupado={ocupado} />}
          {!empresa && !tela.pode_desistir && <Text style={e.apoio}>A diferença veio da troca do caminhão. Volte ao caminhão combinado ou espere a Empresa completar.</Text>}
          {tela.pode_desistir && !empresa && (
            <>
              <Text style={e.apoio}>Se a Empresa não completar, você pode desistir sem culpa.</Text>
              {tela.situacao === 'Contratado'
                ? <Botao secundario e={botoes} texto="Desistir sem culpa" acao={desistir} ocupado={ocupado} />
                : <LinkTexto href={{ pathname: '/frete/cancelar', params: { f: frete } }} texto="Cancelar o Frete sem culpa" />}
            </>
          )}
        </>
      )}

      {!!tela.ciot && <Resumo e={e} rotulo="CIOT" valor={`${tela.ciot.numero}, do caminhão ${asPlacas(tela.ciot.placas)}, até ${dia(tela.ciot.fim_previsto)}`} />}
      {gerando && !tela.app && <Text role="status" style={e.apoio}>A Transportadora pediu o CIOT à ANTT, e a resposta está a caminho.</Text>}
      {digita && !tela.ciot && !gerando && (
        <Text style={e.apoio}>
          {externo
            ? 'Quem gera o CIOT é quem contratou. Peça o número e digite aqui: ele vai no MDF-e.'
            : tela.quem_gera === 'Contratante'
              ? `Neste Frete, é o contratante que gera e digita o CIOT. ${semEle}`
              : `Neste Frete, é a Transportadora que gera o próprio CIOT. ${semEle}`}
        </Text>
      )}
      {!!tela.app && !abaixo && (
        <>
          <DoApp app={tela.app} />
          {tela.app.posso && !gerando && (
            <>
              {tela.app.pede_destinatario && <Campo e={botoes} rotulo="CPF ou CNPJ de quem recebe a carga" formato="documento" valor={destinatario} mudar={setDestinatario} />}
              <Botao e={botoes} texto="Gerar CIOT" ocupado={ocupado} acao={() => fazer(`${DO_APP}gerar`, { placas, destinatario })} />
            </>
          )}
          {!gerando && aberto !== 'por_fora' && <Botao secundario e={botoes} texto="Já gerei o CIOT fora do app" acao={() => setAberto('por_fora')} />}
        </>
      )}
      {digita && tela.sou_eu && !abaixo && !gerando && (tela.ciot ? aberto === 'ciot' : !tela.app || aberto === 'por_fora') && (
        <>
          {!externo && <Text style={e.apoio}>{`${tela.app ? 'Digite o CIOT que você gerou' : 'Gere o CIOT no seu parceiro'}, para o caminhão ${asPlacas(placas)}${tela.app ? '.' : ', e digite aqui. Neste Frete, o app não gera o CIOT.'}`}</Text>}
          <Campo e={botoes} rotulo="Número do CIOT (12 números)" valor={ciot.numero} mudar={(numero) => setCiot({ ...ciot, numero })} keyboardType="number-pad" />
          <Campo e={botoes} rotulo="CPF ou CNPJ de quem gerou" formato="documento" valor={ciot.documento} mudar={(documento) => setCiot({ ...ciot, documento })} />
          <CampoData e={botoes} rotulo="Data de fim do CIOT (dia/mês/ano)" valor={ciot.fim} mudar={(fim) => setCiot({ ...ciot, fim })} />
          {!!tela.fim_sugerido && <Text style={e.apoio}>{`Sugerimos ${dia(tela.fim_sugerido)}: o pior caso da rota, com o descanso do motorista. ${externo ? 'Se quem contratou disse outra data, use a dele.' : 'Use a mesma data no parceiro.'}`}</Text>}
          <Botao e={botoes} secundario={aberto === 'pedagio' || aberto === 'caminhao'} texto="Guardar o CIOT" ocupado={ocupado} acao={() => fazer('registrar', { ...ciot, placas })} />
        </>
      )}
      {digita && tela.sou_eu && !!tela.ciot && !tela.ciot.referencia && aberto !== 'ciot' && <Botao secundario e={botoes} texto="Corrigir o CIOT" acao={corrigirCiot} />}

      {!!vp.tipo && (
        <Resumo e={e} rotulo="Vale-Pedágio"
          valor={vp.tipo === 'Informado' ? `${real(vp.valor)}, comprovante ${vp.comprovante}, fornecedora ${br.documento(vp.fornecedor)}` : externo ? 'Rota sem pedágio' : 'Rota sem pedágio, declarada pela Empresa'} />
      )}
      {!vp.tipo && !empresa && tela.faltam.includes('Vale-Pedágio') && (
        <Text style={e.apoio}>{trocou ? 'O Vale-Pedágio do caminhão novo é da Empresa. A carga não volta a andar sem ele.' : 'O Vale-Pedágio é da Empresa, e ela informa até você chegar à coleta. Não carregue sem ele.'}</Text>
      )}
      {(empresa || externo) && comPedagio && ['Contratado', 'Em execução'].includes(tela.situacao) && ((!vp.tipo && !externo) || aberto === 'pedagio') && (
        <>
          <Text style={e.apoio}>{externo ? 'O Vale-Pedágio é de quem contratou. Peça o comprovante e digite aqui.' : trocou ? 'O caminhão mudou na estrada. A carga só volta a andar com o Vale-Pedágio do caminhão novo.' : 'O Vale-Pedágio precisa estar informado até o caminhão chegar à coleta.'}</Text>
          {!!tela.km_da_volta && <Text style={e.apoio}>Este Frete paga a volta vazia. O Vale-Pedágio cobre a ida e a volta.</Text>}
          <Campo e={botoes} rotulo="CNPJ da fornecedora do Vale-Pedágio" formato="cnpj" valor={pedagio.fornecedor} mudar={(fornecedor) => setPedagio({ ...pedagio, fornecedor })} />
          <Campo e={botoes} rotulo="Número do comprovante" valor={pedagio.comprovante} mudar={(comprovante) => setPedagio({ ...pedagio, comprovante })} keyboardType="number-pad" />
          <Campo e={botoes} rotulo="Valor do Vale-Pedágio (R$)" formato="dinheiro" valor={pedagio.valor} mudar={(valor) => setPedagio({ ...pedagio, valor })} />
          <Botao e={botoes} texto="Guardar o Vale-Pedágio" ocupado={ocupado} acao={() => fazer('informar_pedagio', { ...pedagio, placas, valor: dinheiro(pedagio.valor) })} />
          <Botao secundario e={botoes} texto="A rota não tem pedágio" ocupado={ocupado} acao={() => fazer('sem_pedagio', { placas })} />
        </>
      )}
      {(externo || (empresa && !!vp.tipo)) && comPedagio && aberto !== 'pedagio' && ['Contratado', 'Em execução'].includes(tela.situacao) && (
        <Botao secundario e={botoes} texto={vp.tipo ? 'Corrigir o Vale-Pedágio' : 'Informar o Vale-Pedágio'} acao={() => setAberto('pedagio')} />
      )}

      {(antes || tela.parada) && !empresa && !d?.com_duas && aberto !== 'caminhao' && <Botao secundario e={botoes} texto="Trocar o caminhão" acao={escolherCaminhao} />}
      {aberto === 'caminhao' && (
        <>
          <Text style={e.apoio}>Outro caminhão, ou outros reboques, refaz o piso da ANTT e pede outro CIOT e outro Vale-Pedágio. {externo ? 'Avise quem contratou.' : 'A Empresa é avisada.'}{tela.parada ? ' Na estrada, quem emitiu também encerra o MDF-e do caminhão que parou e emite outro. O CT-e continua o mesmo.' : ''}</Text>
          <Escolha e={daEscolha} rotulo="Caminhão" opcoes={Object.fromEntries(tela.veiculos.filter((v) => v.tipo === 'Tração').map((v) => [v.name, br.placa(v.placa)]))} valor={veiculo} mudar={(v) => setCaminhao({ ...caminhao, veiculo: v })} />
          <Marcar opcoes={Object.fromEntries(tela.veiculos.filter((v) => v.tipo === 'Reboque').map((v) => [v.name, `Reboque ${br.placa(v.placa)}`]))} marcados={reboques} mudar={(v) => setCaminhao({ ...caminhao, reboques: v })} />
          {!!tela.agenda && <DaAgenda carga={carga} agenda={tela.agenda} mudou={trocar} veiculo={veiculo} reboques={reboques} troca />}
          <Botao e={botoes} texto="Confirmar a troca" ocupado={ocupado} acao={trocar} />
          <Botao secundario e={botoes} texto="Não trocar" acao={() => setAberto(undefined)} />
        </>
      )}
      <Aviso texto={erro} />
      <ACancelar frete={frete} ciots={tela.a_cancelar ?? []} depois={ler} />
      <AEncerrar frete={frete} ciots={tela.a_encerrar} entregue={tela.situacao === 'Concluído'} externo={externo} depois={ler} />
      </Placa>
    </>
  );
}
