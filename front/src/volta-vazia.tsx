import { Campo, Escolha } from './componentes';
import { quilometros, real } from './frete';
import { SIM_NAO } from './parada';
import { botoes, daEscolha, Texto } from './pecas';

const MOTIVOS = { 'Não': 'Não', 'Regra sanitária': 'Sim, por regra sanitária', 'Certificação': 'Sim, por certificação' };
export const SEM_VOLTA = { volta_vazia: '', volta_contratada: '', volta_cep: '' };
export type Volta = typeof SEM_VOLTA;
/** O que a Carga, o Frete e a conta do piso dizem da volta vazia que a ANTT manda pagar. */
export type ComVolta = { volta_vazia?: string | null; volta_contratada?: number; destino_da_volta?: string | null; km_da_volta?: number; piso_da_volta?: number };

export const doConteiner = (tipo: string) => /conteinerizada/i.test(tipo);

/** O que vai ao servidor: a resposta de outro tipo de carga, que a tela já não mostra, não vai. */
export const daVolta = (tipo: string, v: Volta) => {
  const volta_vazia = doConteiner(tipo) ? '' : v.volta_vazia;
  const paga = doConteiner(tipo) || (!!volta_vazia && volta_vazia !== 'Não');
  return { volta_vazia, volta_contratada: paga ? v.volta_contratada : '', volta_cep: paga && v.volta_contratada !== '1' ? v.volta_cep : '' };
};

export function PerguntaDaVolta({ tipo, valor, mudar }: { tipo: string; valor: Volta; mudar: (v: Volta) => void }) {
  const conteiner = doConteiner(tipo);
  const paga = conteiner || (!!valor.volta_vazia && valor.volta_vazia !== 'Não');
  return (
    <>
      {conteiner ? <Texto apoio>No contêiner, a ANTT manda pagar também a volta vazia.</Texto> : (
        <>
          <Escolha e={daEscolha} rotulo="Este caminhão só pode levar um tipo de produto, por regra sanitária ou por certificação?" opcoes={MOTIVOS} valor={valor.volta_vazia} mudar={(volta_vazia) => mudar({ ...valor, volta_vazia })} />
          <Texto apoio>É o caso do caminhão que, por causa dessa regra, não pode pegar outra carga na volta. Nesse caso, a ANTT manda pagar também a volta vazia.</Texto>
        </>
      )}
      {paga && <Escolha e={daEscolha} rotulo="O caminhão já tem outra carga contratada para a volta?" opcoes={SIM_NAO} valor={valor.volta_contratada} mudar={(volta_contratada) => mudar({ ...valor, volta_contratada })} />}
      {paga && valor.volta_contratada === '1' && <Texto apoio>A volta não entra no piso. Quem leva vê esta resposta antes de aceitar.</Texto>}
      {paga && valor.volta_contratada === '0' && (
        <>
          <Campo e={botoes} rotulo="CEP do lugar para onde ele volta vazio" formato="cep" valor={valor.volta_cep} mudar={(volta_cep) => mudar({ ...valor, volta_cep })} />
          <Texto apoio>Em branco, vale o lugar da coleta. Os km saem da rota, a partir da última entrega.</Texto>
        </>
      )}
    </>
  );
}

/** As linhas do piso: uma só, ou a ida e a volta vazia separadas. */
export const linhasDoPiso = (piso: number, v: ComVolta): [string, string][] =>
  v.piso_da_volta ? [['Piso da ANTT', real(piso)], ['Parte da ida', real(piso - v.piso_da_volta)], ['Parte da volta vazia', `${real(v.piso_da_volta)}, ${quilometros(v.km_da_volta ?? 0)}`]] : [['Piso da ANTT', real(piso)]];

/** O que a Empresa respondeu, para quem leva ler antes de aceitar. */
export const falaDaVolta = (v: ComVolta) =>
  v.volta_contratada ? 'A Empresa disse que o caminhão já tem outra carga contratada para a volta. Por isso a volta vazia não entra no piso. Se não tiver, não aceite sem falar com ela.'
    : v.km_da_volta ? `O valor já paga a volta vazia${v.destino_da_volta ? ` até ${v.destino_da_volta}` : ''}, que a ANTT manda pagar.` : '';
