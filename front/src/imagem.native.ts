// No app instalado, a foto segue como a câmera a tirou: quem lê é o celular (leitor-danfe.native.ts).
export const prepararFoto = async (foto: Blob): Promise<{ corpo: Blob; chave?: string }> => ({ corpo: foto });
