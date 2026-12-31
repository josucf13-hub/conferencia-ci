import { BotaoLink, Placa, Tela, Texto, Titulo } from '../pecas';

/** Endereço que não existe: link velho ou digitado errado. */
export default function NaoExiste() {
  return (
    <Tela estreita>
      <Titulo>Esta página não existe</Titulo>
      <Placa>
        <Texto>O endereço está errado ou mudou. As suas Notas continuam no lugar.</Texto>
        <BotaoLink href="/inicio" texto="Ir para o Início" />
      </Placa>
    </Tela>
  );
}
