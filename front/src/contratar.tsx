import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { DaAgenda } from './agenda';
import { CiotDoFrete } from './ciot';
import { JuntarCarga } from './dividida';
import { DoEmpregado } from './empregado';
import { Botao, Campo, Escolha, Marcar, Resumo, useAcao } from './componentes';
import { PARCIAL, POR_PERIODO, antesDeFechar, asPlacas, horaParada, pagamento, quando, real, total, type Candidato, type Condicoes, type Detalhe, type FreteFechado, type Perfil } from './frete';
import { HistoricoDaEmpresa } from './historico-da-empresa';
import { Aviso, botoes, daEscolha, documento as pontuado, e, Lista, Placa } from './pecas';
import { useNaVolta } from './reler';
import { DoRepasse } from './repasse';
import { DaReputacao } from './reputacao';
import * as br from './formatos';
import { SeloDeTeste } from './de-teste';

const API = 'rota.frete.contratacao.';
const MESMA_PESSOA = 'Neste Frete, a mesma pessoa está dos dois lados. Ele não conta na Reputação.';
// No Aceite imediato só há candidato quando a mesma pessoa está dos dois lados, e outro Gestor aprova (#122).
const ESCOLHE = ['Candidatura', 'Aceite imediato'];
type Tela = { carga: Detalhe; recarregar: () => Promise<unknown> };

const DoPerfil = ({ p }: { p: Perfil }) => (
  <>
    <Resumo e={e} rotulo={p.tipo} valor={`${p.nome}, ${pontuado(p.documento)}`} />
    <Resumo e={e} rotulo="RNTRC" valor={p.rntrc || 'Não informado'} />
    <Resumo e={e} rotulo="Apólice do seguro da carga" valor={p.seguro ? 'Informada' : 'Não informada'} />
    {!!p.reputacao && <DaReputacao r={p.reputacao} />}
  </>
);

const daCarga = (carga: string): Promise<FreteFechado[]> => chamar(`${API}da_carga?carga=${encodeURIComponent(carga)}`);

/** O Frete fechado, igual para os dois lados. */
const Fechado = ({ frete, ler, sair }: { frete: FreteFechado; ler: () => Promise<unknown>; sair?: (recado: string) => void }) => (
  <>
    <SeloDeTeste teste={frete.teste} />
    <Placa titulo={`Frete ${frete.situacao.toLowerCase()}`}>
    {frete.lado === 'Contratante' ? <DoPerfil p={frete.contratado} /> : <Resumo e={e} rotulo="Contratante" valor={frete.contratante_nome} />}
    <Resumo e={e} rotulo="Caminhão" valor={`${asPlacas(frete.placas)} (${frete.eixos} eixos)`} />
    {!!frete.parado && <Resumo e={e} rotulo="Capacidade e espera" valor={horaParada(frete.parado)} />}
    <Resumo e={e} rotulo="Total previsto" valor={total(frete)} />
    <Resumo e={e} rotulo="Pagamento combinado" valor={pagamento(frete)} />
    {!!frete.mesma_pessoa && <Text style={e.apoio}>{MESMA_PESSOA}</Text>}
    <DoRepasse r={frete.repasse} frete={frete.name} />
    </Placa>
    <CiotDoFrete frete={frete.name} carga={frete.carga} recarregar={ler} sair={sair} />
  </>
);

/** O lado de quem leva: o que conferir, com que caminhão, e candidatar-se, aceitar ou responder ao convite (#95). */
export function Contratado({ carga, recarregar }: Tela) {
  const { erro, ocupado, agir, calado } = useAcao();
  const [fretes, setFretes] = useState<FreteFechado[]>([]); // a Transportadora pode levar mais de um caminhão da mesma Carga (#115)
  const frete = fretes.find((f) => f.situacao === 'Convidado');
  const fechados = fretes.filter((f) => f.situacao !== 'Convidado');
  const [condicoes, setCondicoes] = useState<Condicoes>();
  const [escolhido, setVeiculo] = useState('');
  const [reboques, setReboques] = useState<string[]>([]);
  const [junto, setJunto] = useState(''); // o Frete em que esta Carga entra (#117)
  const [eixos, setEixos] = useState('');
  const [recado, setRecado] = useState('');
  const leitura = useRef(0);

  const ler = useCallback(async () => {
    const ativos = (await daCarga(carga.name)).filter((f) => f.situacao !== 'Cancelado');
    setFretes(ativos);
    const cabeOutro = (carga.caminhoes ?? 1) > 1 && ['Publicada', PARCIAL].includes(carga.situacao);
    if (ativos.length && !cabeOutro && !ativos.some((f) => f.situacao === 'Convidado')) return setCondicoes(undefined);
    // A agenda depende dos eixos do que está marcado (#96). Se a marca mudou enquanto isso, vale a leitura mais nova.
    const esta = (leitura.current += 1);
    const c: Condicoes = await chamar(`${API}condicoes`, { carga: carga.name, veiculo: escolhido || null, reboques, ...(junto ? { junto } : {}) });
    if (esta === leitura.current) setCondicoes(c);
  }, [carga.name, carga.caminhoes, carga.situacao, escolhido, junto, reboques]);
  useEffect(() => {
    agir(ler);
  }, [agir, ler]);
  useNaVolta(() => calado(ler));

  const dosFechados = fechados.map((f) => (
    <Fechado key={f.name} frete={f} ler={ler} sair={(texto) => { setRecado(texto); setCondicoes(undefined); setFretes((antes) => antes.filter((x) => x.name !== f.name)); }} />
  ));
  // O caminhão que já leva esta Carga não leva outra parte dela.
  const livres = condicoes?.veiculos.filter((v) => !fechados.some((f) => f.placas?.includes(v.placa))) ?? [];
  const tracoes = livres.filter((v) => v.tipo === 'Tração');
  if (fechados.length && !frete && (condicoes?.tipo !== 'Transportadora' || !tracoes.length)) return <>{dosFechados}</>;
  // Quem recusou o convite não lê mais a Carga: fica só o recado.
  if (!condicoes)
    return recado ? (
      <Aviso tom="info" texto={recado} />
    ) : (
      <Aviso texto={erro} />
    );

  const veiculo = tracoes.find((v) => v.name === escolhido)?.name || (tracoes.length === 1 ? tracoes[0].name : '');
  const escolha = { valor: condicoes.valor, veiculo: veiculo || null, reboques, ...(condicoes.dividir?.junto ? { junto: condicoes.dividir.junto } : {}) };
  // Depois de fechar, ou se outro levou, a Carga e as condições são outras: lê tudo de novo.
  const depois = async () => {
    setVeiculo('');
    setReboques([]);
    await recarregar();
    await ler();
  };
  const candidatar = () =>
    agir(async () => {
      const feita = await chamar(`${API}candidatar`, { carga: carga.name, ...escolha });
      setRecado(feita.aviso || 'Candidatura enviada. A Empresa vai ver o seu perfil e escolher.');
      await ler();
    });
  const retirar = () =>
    agir(async () => {
      await chamar(`${API}retirar`, { candidatura: condicoes.candidatura!.name });
      setRecado('Candidatura retirada.');
      await ler();
    });
  const aceitar = () =>
    agir(async () => {
      const { aprovacao } = await chamar(`${API}aceitar`, { carga: carga.name, ...escolha });
      if (aprovacao) setRecado('Pedido enviado. O Frete fecha quando outro Gestor da Empresa aprovar.'); // a mesma pessoa dos dois lados (#122)
      await depois();
    });
  const aceitarConvite = () => agir(async () => { await chamar(`${API}responder`, { frete: frete!.name, aceita: 1, ...escolha }); await depois(); });
  const recusar = () =>
    agir(async () => {
      await chamar(`${API}responder`, { frete: frete!.name, aceita: 0 });
      setFretes(fechados);
      setCondicoes(undefined);
      setRecado('Convite recusado.');
    });
  const pedirAviso = () => agir(async () => { await chamar('rota.nucleo.cadastro.pedir_aviso_da_cnta', {}); await ler(); });

  const candidatada = condicoes.candidatura?.situacao === 'Enviada';
  const pode = !condicoes.impedimento && !condicoes.empregado && !condicoes.agenda?.motivo;
  const doConjunto = condicoes.veiculos.filter((v) => v.name === veiculo || reboques.includes(v.name));
  const soma = doConjunto.reduce((n, v) => n + v.eixos, 0);
  const faltaEixo = !!soma && soma < carga.eixos;
  // No Aceite imediato a Empresa não escolhe quem leva: o servidor recusa menos eixos que o pedido.
  const naoFecha = faltaEixo && carga.modalidade === 'Aceite imediato';
  const semEixos = doConjunto.find((v) => !v.eixos);
  const fechaJa = pode && !semEixos && !frete && carga.modalidade === 'Aceite imediato';
  const seCandidata = pode && !semEixos && !frete && carga.modalidade === 'Candidatura';
  const salvarEixos = () =>
    agir(async () => {
      const onde = condicoes.tipo === 'Transportadora' ? 'empresa' : 'cadastro';
      await chamar(`rota.nucleo.${onde}.salvar_veiculo`, { nome: semEixos!.name, eixos: Number(eixos) || null });
      setEixos('');
      await ler();
    });

  return (
    <>
    {dosFechados}
    <Placa titulo={frete ? 'Você foi convidado' : fechados.length ? 'Levar mais um caminhão desta Carga' : 'Antes de fechar, confira'}>
      {!!frete?.convite_vence_em && <Text style={e.apoio}>{`Responda até ${quando(frete.convite_vence_em)}. Recusar não conta contra você.`}</Text>}
      <Resumo e={e} rotulo="Total previsto para você" valor={total(condicoes)} />
      <Resumo e={e} rotulo="Como e quando recebe" valor={pagamento(condicoes)} />
      <HistoricoDaEmpresa carga={carga.name} />
      {!!condicoes.repasse && (
        <Text style={e.apoio}>
          {`A Transportadora já fechou este frete e repassa a você. O endereço completo aparece quando você fechar. ${condicoes.repasse.mdfe_de_quem_leva ? 'O MDF-e da viagem é seu: saem o seu CT-e e o seu MDF-e.' : 'O MDF-e da viagem é dela: sai só o seu CT-e.'}`}
        </Text>
      )}
      {!!carga.reputacao && <DaReputacao r={carga.reputacao} />}
      {[...condicoes.avisos, condicoes.mesma_pessoa].filter(Boolean).map((a) => (
        <Text key={a} style={e.apoio}>
          {a}
        </Text>
      ))}
      <Aviso tom="aviso" texto={condicoes.impedimento ?? ''} />
      {!!condicoes.empregado && <DoEmpregado carga={carga.name} empregado={condicoes.empregado} mudou={ler} />}
      {!condicoes.impedimento && !condicoes.empregado && !!condicoes.agenda && <DaAgenda carga={carga.name} agenda={condicoes.agenda} mudou={ler} veiculo={veiculo || null} reboques={reboques} junto={condicoes.dividir?.junto} />}
      {condicoes.pode_pedir_aviso &&
        (condicoes.aviso_pedido ? (
          <Text style={e.apoio}>Avisaremos por e-mail quando a emissão pela CNTA abrir.</Text>
        ) : (
          <Botao e={botoes} texto="Avisar quando abrir" acao={pedirAviso} ocupado={ocupado} />
        ))}
      {!condicoes.impedimento && (
        <>
          {tracoes.length > 1 && <Escolha e={daEscolha} rotulo="Caminhão" opcoes={Object.fromEntries(tracoes.map((v) => [v.name, br.placa(v.placa)]))} valor={veiculo} mudar={setVeiculo} />}
          {tracoes.length === 1 && <Resumo e={e} rotulo="Caminhão" valor={br.placa(tracoes[0].placa)} />}
          <Marcar opcoes={Object.fromEntries(livres.filter((v) => v.tipo === 'Reboque').map((v) => [v.name, `Reboque ${br.placa(v.placa)}`]))} marcados={reboques} mudar={setReboques} />
          {!!semEixos && (
            <>
              {condicoes.muda_os_eixos === false ? <Aviso tom="aviso" texto={`Falta o número de eixos do ${br.placa(semEixos.placa)}. Peça ao Gestor para informar em Frota.`} /> : (
                <>
                  <Campo e={botoes} rotulo={`Quantos eixos tem o ${br.placa(semEixos.placa)}?`} valor={eixos} mudar={setEixos} keyboardType="number-pad" />
                  <Botao e={botoes} texto="Salvar os eixos" acao={salvarEixos} ocupado={ocupado} />
                </>
              )}
            </>
          )}
          {!semEixos && <Aviso tom="aviso" texto={condicoes.abaixo_do_piso ?? ''} />}
          {!semEixos && faltaEixo && (
            <Aviso tom={naoFecha ? 'aviso' : 'info'} texto={`A Carga pede ${carga.eixos} eixos (${carga.veiculo_exigido}) e o que você marcou tem ${soma}.${naoFecha ? ' No Aceite imediato só fecha quem tem os eixos pedidos.' : ''}`} />
          )}
        </>
      )}
      {!condicoes.impedimento && !!condicoes.dividir && <JuntarCarga dividir={condicoes.dividir} mudar={setJunto} />}
      {carga.modalidade === POR_PERIODO && <Text style={e.apoio}>Esta Carga é do seu contrato por período. Quem fecha o Frete é a Empresa.</Text>}
      <Aviso tom="info" texto={recado} />
      <Aviso texto={erro} />
      {fechaJa && !naoFecha && !candidatada && <Text style={e.texto}>O primeiro que aceitar leva.</Text>}
      {seCandidata && <Text style={e.texto}>A Empresa escolhe entre os candidatos.</Text>}
      {pode && !semEixos && !!frete && <Botao e={botoes} texto={`Aceitar o convite por ${real(condicoes.valor)}`} acao={aceitarConvite} ocupado={ocupado} />}
      {!!frete && <Botao secundario e={botoes} texto="Recusar o convite" acao={recusar} ocupado={ocupado} />}
      {fechaJa && !naoFecha && !candidatada && <Botao e={botoes} texto={`Aceitar o Frete por ${real(condicoes.valor)}`} acao={aceitar} ocupado={ocupado} />}
      {seCandidata && <Botao e={botoes} texto={`${candidatada ? 'Atualizar a candidatura' : 'Candidatar-me'} por ${real(condicoes.valor)}`} acao={candidatar} ocupado={ocupado} />}
      {!frete && candidatada && (
        <>
          <Text style={e.apoio}>{`Você se candidatou por ${real(condicoes.candidatura!.valor)}. Agora é a Empresa que escolhe.`}</Text>
          <Botao secundario e={botoes} texto="Retirar a candidatura" acao={retirar} ocupado={ocupado} />
        </>
      )}
    </Placa>
    </>
  );
}

/** O lado da Empresa que publicou: candidatos, convite e quem fechou (#95). */
export function Contratante({ carga, recarregar }: Tela) {
  const { erro, ocupado, agir, calado } = useAcao();
  const [fretes, setFretes] = useState<FreteFechado[]>();
  const [candidatos, setCandidatos] = useState<Candidato[]>([]);
  const [documento, setDocumento] = useState('');

  const ler = useCallback(async () => {
    setFretes(await daCarga(carga.name));
    if (ESCOLHE.includes(carga.modalidade)) setCandidatos(await chamar(`${API}candidatos?carga=${encodeURIComponent(carga.name)}`));
  }, [carga.name, carga.modalidade]);
  useEffect(() => {
    agir(ler);
  }, [agir, ler]);
  useNaVolta(() => calado(ler));

  const aberta = ['Publicada', PARCIAL].includes(carga.situacao);
  const fechados = fretes?.filter((f) => !['Convidado', 'Cancelado'].includes(f.situacao)) ?? [];
  const convites = fretes?.filter((f) => f.situacao === 'Convidado') ?? [];
  const cabeOutro = aberta && fechados.length + convites.length < (carga.caminhoes ?? 1);
  const contratar = (x: Candidato) => agir(async () => { await chamar(`${API}escolher`, { candidatura: x.name, capacidade_kg: x.parado?.capacidade_kg }); await recarregar(); await ler(); });
  const fecharPeloContrato = () =>
    agir(async () => {
      const { motivo } = await chamar('rota.frete.periodo.fechar', { carga: carga.name });
      await recarregar();
      await ler();
      if (motivo) throw new Error(motivo);
    });
  const convidar = () => agir(async () => { await chamar(`${API}convidar`, { carga: carga.name, documento }); setDocumento(''); await ler(); });

  if (!fretes) return <Aviso texto={erro} />;
  const dosFechados = fechados.map((f) => <Fechado key={f.name} frete={f} ler={ler} />);
  if (fechados.length && !aberta) return <>{dosFechados}</>;
  return (
    <>
      {dosFechados}
      {(carga.caminhoes ?? 1) > 1 && <Text role="status" style={e.apoio}>{`${fechados.length} de ${carga.caminhoes} caminhões contratados.`}</Text>}
      {(carga.modalidade === 'Candidatura' || !!candidatos.length) && (
        <Placa titulo="Candidatos">
          {!candidatos.length && (
            <Text style={e.apoio}>
              {carga.candidatos_em ? `Com a prioridade de Entidade, os candidatos aparecem em ${quando(carga.candidatos_em)}, todos juntos.` : 'Ninguém se candidatou ainda.'}
            </Text>
          )}
          <Lista>{candidatos.filter((x) => x.situacao !== 'Escolhida').map((x) => (
            <View key={x.name} role="article" aria-label={`Candidato ${x.perfil.nome}`} style={{ gap: 12 }}>
              <DoPerfil p={x.perfil} />
              <Resumo e={e} rotulo="Eixos" valor={x.eixos < carga.eixos ? `${x.eixos} (a Carga pede ${carga.eixos})` : String(x.eixos)} />
              {!!x.parado && <Resumo e={e} rotulo="Capacidade e espera" valor={horaParada(x.parado)} />}
              <Resumo e={e} rotulo="Total previsto" valor={total(x)} />
              {x.abaixo_do_piso && <Aviso tom="aviso" texto={`Com ${x.eixos} eixos, o piso da ANTT é ${real(x.piso)}. Para contratar, suba o valor da Carga.`} />}
              {x.mesma_pessoa && <Text style={e.apoio}>{`${MESMA_PESSOA} Se a Empresa tem outro Gestor, é ele quem contrata.`}</Text>}
              {aberta && !x.abaixo_do_piso && <Botao e={botoes} texto={`Contratar ${x.perfil.nome}`} acao={() => contratar(x)} ocupado={ocupado} />}
            </View>
          ))}</Lista>
        </Placa>
      )}
      {carga.modalidade === POR_PERIODO && aberta && (
        <Placa titulo="Contrato por período">
          <Text style={e.apoio}>O Frete desta Carga ainda não fechou. Ela não aparece no Mural: só leva o caminhão do contrato.</Text>
          <Botao e={botoes} texto="Fechar pelo contrato" acao={fecharPeloContrato} ocupado={ocupado} />
        </Placa>
      )}
      {carga.modalidade === 'Convite' && (
        <Placa titulo="Convite">
          {fretes.filter((f) => f.situacao === 'Cancelado').map((f) => (
            <Text key={f.name} style={e.apoio}>{`${f.contratado.nome}: ${f.motivo_do_cancelamento?.toLowerCase()}.`}</Text>
          ))}
          {convites.map((convite) => (
            <Text key={convite.name} role="status" style={e.apoio}>{`Convite enviado a ${convite.contratado.nome}. O prazo para responder vai até ${quando(convite.convite_vence_em!)}.`}</Text>
          ))}
          {cabeOutro && (
            <>
              <Campo e={botoes} rotulo="CPF ou CNPJ de quem vai levar" formato="documento" valor={documento} mudar={setDocumento} />
              {!!carga.estadia && <Text style={e.apoio}>{antesDeFechar(carga.estadia, carga.peso_kg)}</Text>}
              <Botao e={botoes} texto="Convidar" acao={convidar} ocupado={ocupado} />
            </>
          )}
        </Placa>
      )}
      <Aviso texto={erro} />
    </>
  );
}
