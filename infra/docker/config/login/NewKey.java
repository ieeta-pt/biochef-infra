import java.math.BigInteger;
import java.security.KeyPairGenerator;
import java.security.interfaces.RSAPrivateCrtKey;
import java.util.Arrays;
import java.util.Base64;

/** Prints a new key for the mock LS Login to sign tokens and visas with, as a JWK set. */
class NewKey {
    static String field(String name, BigInteger value) {
        byte[] bytes = value.toByteArray();
        if (bytes[0] == 0) bytes = Arrays.copyOfRange(bytes, 1, bytes.length);
        return ",\"" + name + "\":\"" + Base64.getUrlEncoder().withoutPadding().encodeToString(bytes) + "\"";
    }

    public static void main(String[] args) throws Exception {
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        RSAPrivateCrtKey k = (RSAPrivateCrtKey) generator.generateKeyPair().getPrivate();
        System.out.println("{\"keys\":[{\"kty\":\"RSA\",\"kid\":\"rsa1\",\"alg\":\"RS256\",\"use\":\"sig\""
            + field("n", k.getModulus()) + field("e", k.getPublicExponent()) + field("d", k.getPrivateExponent())
            + field("p", k.getPrimeP()) + field("q", k.getPrimeQ()) + field("dp", k.getPrimeExponentP())
            + field("dq", k.getPrimeExponentQ()) + field("qi", k.getCrtCoefficient()) + "}]}");
    }
}
