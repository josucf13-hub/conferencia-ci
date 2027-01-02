// A porta do Frete no Início e em Suas viagens. "Frete ligado" no Desk (#92): a trava é do servidor; aqui só some a entrada.
// O app da Nota (#126) recebe sempre desligado. Fica também sem sinal e com o plano parado: a Viagem abre da cópia do aparelho.
import { comFrete } from './cadastro';
import { LinhaLink, Placa } from './pecas';

export function EntradaDoFrete() {
  if (!comFrete()) return null;
  return (
    <Placa titulo="Frete">
      <LinhaLink icone="truck" titulo="Abrir o Frete" sub="Cargas, seus Fretes e a Viagem" href="/frete" />
      <LinhaLink icone="user" titulo="Administro uma Entidade" href="/entidade" />
    </Placa>
  );
}
