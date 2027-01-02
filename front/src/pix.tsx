// Onde a pessoa ou a Empresa recebe o frete (infBanc do MDF-e): a chave PIX com um toque, ou o banco para quem não usa PIX.
import { Campo } from './componentes';
import { CampoPreenchido } from './confira';
import * as br from './formatos';
import { CampoBanco } from './lista-oficial';
import { LinhaLink, Recolhido } from './pecas';

type Conta = Partial<Record<'pix' | 'banco' | 'agencia', string>>;

/** `prontas`: [chave, de quem é]. Chave errada manda o dinheiro para outro: a linha mostra a chave inteira, e só entra com o toque. */
export function CampoPix({ valor, mudar, prontas }: { valor: Conta; mudar: (c: keyof Conta, v: string) => void; prontas: (readonly [string | false | null | undefined, string])[] }) {
  return (
    <>
      <CampoPreenchido rotulo="Chave PIX onde recebe o frete" valor={valor.pix ?? ''} texto={br.pix(valor.pix ?? '')} mudar={(v) => mudar('pix', v)} />
      {valor.pix ? null : prontas.map(([chave, sub]) => (chave ? <LinhaLink key={sub} icone="banknote" titulo={br.pix(chave)} sub={sub} acao={() => mudar('pix', chave)} /> : null))}
      <Recolhido titulo="Não uso PIX" aberto={!!valor.banco}>
        <CampoBanco rotulo="Banco (nome ou número)" valor={valor.banco ?? ''} mudar={(v) => mudar('banco', v)} />
        <Campo rotulo="Agência" valor={valor.agencia ?? ''} mudar={(v) => mudar('agencia', v)} keyboardType="number-pad" />
      </Recolhido>
    </>
  );
}
