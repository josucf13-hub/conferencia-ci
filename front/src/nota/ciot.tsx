// O CIOT e o pagamento do frete: a parte do formulário, o CIOT guardado depois do frete na cidade (#66), o CIOT que
// ficou aberto na ANTT e o aviso dela (#89).
import { Fragment } from 'react';
import { Text } from 'react-native';

import { chamar, naFila } from '../api';
import { assinatura } from '../aparelho';
import { Botao, Campo, Escolha, Resumo } from '../componentes';
import { CampoData } from '../data';
import { aPrazo, BANCO, CIOT, DATAS, lerParcelas, PAGAMENTO, PLACA_CIOT, PRAZO, SIM_NAO } from './campos';
import { API, Faixa, lerNota, Linhas, Placa, useEstilos, type Agir, type Nota } from './comum';
import type { Formulario } from './formulario';

export function CiotDepois({ aviso }: { aviso: { texto: string; mensagem: string } }) {
  const { e } = useEstilos();
  return (
    <>
      <Text style={e.texto}>{aviso.texto}</Text>
      <Text style={e.texto}>Mensagem pronta para quem contratou:</Text>
      <Text selectable style={e.texto}>{aviso.mensagem}</Text>
    </>
  );
}

// O texto guardado segue uma parcela por linha, "2027-01-04 4200,00"; a tela mostra um dia e um valor para cada uma.
export function Parcelas({ f }: { f: Formulario }) {
  const { e } = useEstilos();
  const linhas = f.parcelas.split('\n').map((l) => [l.split(' ')[0], l.split(' ').slice(1).join(' ')]);
  const gravar = (novas: string[][]) => (f.setParcelas(novas.map((l) => l.join(' ')).join('\n')), f.corrigido('parcelas'));
  const trocar = (i: number, coluna: number) => (v: string) => gravar(linhas.map((l, n) => (n === i ? l.map((x, c) => (c === coluna ? v : x)) : l)));
  return (
    <>
      {linhas.map(([vencimento, valor], i) => (
        <Fragment key={i}>
          <CampoData e={e} rotulo={`Vencimento da ${i + 1}ª parcela`} valor={vencimento} mudar={trocar(i, 0)} />
          <Campo e={e} rotulo={`Valor da ${i + 1}ª parcela (R$)`} formato="dinheiro" valor={valor} mudar={trocar(i, 1)} />
        </Fragment>
      ))}
      {f.erros.parcelas ? <Text role="alert" style={e.erro}>{f.erros.parcelas}</Text> : null}
      <Botao e={e} secundario texto="Mais uma parcela" acao={() => gravar([...linhas, ['', '']])} />
      {linhas.length > 1 ? <Botao e={e} secundario texto="Tirar a última parcela" acao={() => gravar(linhas.slice(0, -1))} /> : null}
    </>
  );
}

export const DE_QUEM_E_O_CIOT = 'Quem contratou o frete gera o CIOT na ANTT e passa o número a você. Se ele ainda não passou, peça antes de sair.';

export function CiotEPagamento({ f, nota, paraTac }: { f: Formulario; nota?: Nota; paraTac: boolean }) {
  const { e, escolha } = useEstilos();
  // Com mais de uma Empresa na viagem (#117), cada uma paga do jeito que combinou: o app pede as contas das duas formas.
  const formas = nota?.contratantes?.length ? nota.contratantes.map((c) => c.forma) : [nota?.pagamento_forma];
  const banco = formas.includes('Transferência bancária'), pix = formas.some((x) => x !== 'Transferência bancária');
  return (
    <Placa titulo="CIOT e pagamento">
      {nota?.empresa && !f.travados.length ? (
        <Escolha e={escolha} rotulo="CIOT obtido por fora? (quando o gerador do CIOT está fora)" opcoes={SIM_NAO} valor={f.campos.ciot_digitado ?? '0'} mudar={f.mudar('ciot_digitado')} />
      ) : null}
      {paraTac || f.travados.length || nota?.ciot_gera ? null : <Text style={e.apoio}>{DE_QUEM_E_O_CIOT}</Text>}
      <Linhas f={f} lista={banco ? CIOT.flatMap((l) => (l[0] === 'pagamento_pix' ? [...(pix ? [l] : []), ...BANCO] : [l])) : CIOT} />
      {paraTac || f.travados.length ? null : <Text style={e.apoio}>Em branco, quem paga é quem paga o frete na carga. Com a chave PIX guardada em Eu, Onde você recebe, ela entra sozinha.</Text>}
      {f.travados.length ? (
        <Resumo e={e} rotulo="Pagamento do frete" valor={f.campos.pagamento_a_prazo === '1' ? aPrazo(f.campos.pagamento_adiantamento, lerParcelas(f.parcelas)) : 'À vista'} />
      ) : (
        <Escolha e={escolha} rotulo="Pagamento do frete" opcoes={PAGAMENTO} valor={f.campos.pagamento_a_prazo ?? '0'} mudar={f.mudar('pagamento_a_prazo')} />
      )}
      {f.campos.pagamento_a_prazo === '1' && !f.travados.length ? (
        <>
          <Text style={e.texto}>A prazo, o frete se paga em até 30 dias úteis (Lei 13.703/2018, art. 7º, § 12). O adiantamento e as parcelas somam o valor do frete; o MDF-e os leva, e o CIOT traz o mesmo prazo.</Text>
          <Linhas f={f} lista={PRAZO} />
          <Parcelas f={f} />
        </>
      ) : null}
      {paraTac ? <Linhas f={f} lista={PLACA_CIOT} /> : null}
      {nota?.ciot_gera ? <Linhas f={f} lista={DATAS} /> : null}
    </Placa>
  );
}

export function CiotDaNota({ f, nota, agir }: { f: Formulario; nota?: Nota; agir: Agir }) {
  const { e } = useEstilos();
  if (!nota) return null;
  return (
    <>
      {nota.ciot_aviso && nota.situacao === 'Autorizada' ? (
        <Placa titulo="CIOT">
          <CiotDepois aviso={nota.ciot_aviso} />
          <Linhas f={f} lista={CIOT.slice(0, 2)} />
          <Botao e={e} texto="Guardar o CIOT" acao={() => agir(() => chamar(`${API}.salvar`, { nota: nota.name, ciot: f.campos.ciot, ciot_documento: f.campos.ciot_documento }))} />
        </Placa>
      ) : null}

      {nota.ciot_aberto ? (
        <Placa titulo="CIOT aberto na ANTT">
          <Faixa tom="erro" texto={nota.ciot_aberto} />
          <Botao e={e} texto="Encerrar o CIOT" acao={() => agir(async () => {
            await naFila('rota.emissor.ciot.encerrar', { nota: nota.name }, await assinatura('Encerrar CIOT', nota.name));
            return lerNota(nota.name);
          })} />
        </Placa>
      ) : null}

      {nota.antt_aviso ? (
        <Placa titulo="Aviso do CIOT">
          <Faixa tom="aviso" texto={nota.antt_aviso} />
        </Placa>
      ) : null}
    </>
  );
}
