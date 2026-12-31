// Depois de ler a DANFE, a tela pergunta só o que o servidor diz que falta (campos_com_erro). O resto fica em Ver tudo.
import { useState } from 'react';

import { chamar } from '../api';
import { Caminho } from '../cidade';
import { Botao, Campo } from '../componentes';
import { porque } from '../mensagem';
import { Aviso, Dados, Placa } from '../pecas';
import { APOLICE, CARGA, CIOT, DATAS, naCidade, PAGAMENTO, PERCURSO, PRAZO, SEGURO, TIPO_CARGA, TOMADOR } from './campos';
import { CamposDaParte, Linhas, useEstilos, type Nota } from './comum';
import type { Formulario } from './formulario';

const SIMPLES = [...PERCURSO, ...CARGA, ...CIOT, ...PRAZO, ...DATAS, ...APOLICE];
const daqui = (campo: string) => /^(nfes|percurso|(remetente|destinatario)\..+)$/.test(campo) || SIMPLES.some(([c]) => c === campo);

/** Se esta tela resolve alguma falta da Nota. O que ela não tem (o caminhão, o RNTRC) aparece no Conferir. */
export const temOQuePerguntar = (nota: Nota) => (nota.campos_com_erro ?? []).some((x) => daqui(x.campo));

export function FaltaSoIsto({ f, nota, conferir, verTudo }: { f: Formulario; nota: Nota; conferir: () => void; verTudo: () => void }) {
  const { e } = useEstilos();
  const { campos } = f;
  const faltam = new Set((nota.campos_com_erro ?? []).map((x) => naCidade(x.campo)));
  // O campo vazio já é a pergunta: o aviso em vermelho fica só no que veio preenchido e o servidor recusou.
  const valorDe = (campo: string) => {
    const [parte, dado] = campo.split('.');
    return campo === 'nfes' ? f.chaves : dado ? (parte === 'remetente' ? f.remetente : f.destinatario)[dado] : campos[campo];
  };
  const g = { ...f, erros: Object.fromEntries(Object.entries(f.erros).filter(([campo]) => valorDe(campo))) };
  const daParte = (parte: string) => [...faltam].filter((c) => c.startsWith(`${parte}.`)).map((c) => c.slice(parte.length + 1));
  const [apolice, setApolice] = useState<{ tom: 'info' | 'erro'; texto: string }>();
  // O seguro próprio se digita uma vez: guardado no cadastro, entra sozinho nas próximas Notas (Nota._apolice_propria).
  const doSeguro = { seguradora: campos.seguradora, seguradora_cnpj: campos.seguradora_cnpj, apolice: campos.apolice };
  const guardarApolice = faltam.has('apolice') && (campos.seguro_responsavel ?? '1') === '1' && !nota.empresa && Object.values(doSeguro).every((v) => v?.trim());
  const guardar = () => chamar('rota.nucleo.cadastro.salvar_apolice', doSeguro).then(
    () => setApolice({ tom: 'info', texto: 'Apólice guardada em Documentos. Na próxima Nota ela já vem preenchida.' }),
    (erro) => setApolice({ tom: 'erro', texto: porque(erro) }),
  );
  const simples = SIMPLES.filter(([c]) => faltam.has(c));
  const remetente = daParte('remetente');
  const destinatario = daParte('destinatario');
  return (
    <>
      {simples.length || faltam.has('nfes') || faltam.has('percurso') ? (
        <Placa>
          {faltam.has('nfes') ? (
            <Campo e={e} rotulo="Chaves das NF-e (uma por linha)" valor={f.chaves} mudar={(v) => (f.setChaves(v), f.corrigido('nfes'))} erro={g.erros.nfes} linhas />
          ) : null}
          <Linhas f={g} lista={simples} />
          {guardarApolice && apolice?.tom !== 'info' ? <Botao e={e} texto="Guardar esta apólice para as próximas Notas" acao={guardar} secundario /> : null}
          {apolice ? <Aviso tom={apolice.tom} texto={apolice.texto} /> : null}
          {faltam.has('percurso') ? (
            <Caminho e={e} origem={campos.origem_uf} destino={campos.destino_uf} valor={campos.percurso} mudar={f.mudar('percurso')} erro={f.erros.percurso} />
          ) : null}
        </Placa>
      ) : null}
      {remetente.length ? <CamposDaParte f={g} titulo="Remetente" parte="remetente" valor={f.remetente} setValor={f.setRemetente} so={remetente} /> : null}
      {destinatario.length ? <CamposDaParte f={g} titulo="Destinatário" parte="destinatario" valor={f.destinatario} setValor={f.setDestinatario} so={destinatario} /> : null}
      {f.cidade ? <Aviso tom="info" texto={f.cidade} /> : null}
      <Placa titulo="Já marcado">
        <Dados
          linhas={[
            ['Quem paga o frete', TOMADOR[(campos.toma ?? '0') as keyof typeof TOMADOR] ?? ''],
            ['Tipo de carga', TIPO_CARGA[(campos.tipo_carga ?? '05') as keyof typeof TIPO_CARGA] ?? ''],
            ['Quem fez o seguro', SEGURO[(campos.seguro_responsavel ?? '1') as keyof typeof SEGURO] ?? ''],
            ['Pagamento do frete', PAGAMENTO[(campos.pagamento_a_prazo ?? '0') as keyof typeof PAGAMENTO] ?? ''],
          ]}
        />
      </Placa>
      <Botao e={e} texto="Conferir" acao={conferir} />
      <Botao e={e} texto="Ver tudo" acao={verTudo} secundario />
    </>
  );
}
