import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.DexFile;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;

/**
 * Replaces one or more target classes (and their $inner classes) in an existing DEX file
 * with classes compiled into a patch DEX file, preserving all other classes intact.
 */
public class DexClassReplacer {
    public static void main(String[] args) throws Exception {
        if (args.length < 4) {
            System.err.println("Usage: DexClassReplacer <base.dex> <patch.dex> <out.dex> <classPrefixDescriptor> [...]");
            System.err.println("Example prefix: Lcom/socialquantum/acountry/iap/PaymentSystemGP_R3");
            System.exit(2);
        }
        File baseFile = new File(args[0]);
        File patchFile = new File(args[1]);
        File outFile = new File(args[2]);
        int prefixCount = args.length - 3;
        String[] exactDescs = new String[prefixCount];
        String[] innerPrefixes = new String[prefixCount];
        for (int i = 0; i < prefixCount; i++) {
            String prefix = args[3 + i];
            exactDescs[i] = prefix + ";";
            innerPrefixes[i] = prefix + "$";
        }

        DexFile baseDex = DexFileFactory.loadDexFile(baseFile, Opcodes.getDefault());
        DexFile patchDex = DexFileFactory.loadDexFile(patchFile, Opcodes.getDefault());

        DexPool pool = new DexPool(baseDex.getOpcodes());
        int kept = 0;
        int removed = 0;
        for (ClassDef cd : baseDex.getClasses()) {
            String type = cd.getType();
            boolean shouldRemove = false;
            for (int i = 0; i < prefixCount; i++) {
                if (type.equals(exactDescs[i]) || type.startsWith(innerPrefixes[i])) {
                    shouldRemove = true;
                    break;
                }
            }
            if (shouldRemove) {
                removed++;
                continue;
            }
            pool.internClass(cd);
            kept++;
        }

        int added = 0;
        for (ClassDef cd : patchDex.getClasses()) {
            pool.internClass(cd);
            added++;
        }

        pool.writeTo(new FileDataStore(outFile));
        System.out.println("DexClassReplacer: kept=" + kept + " removed=" + removed + " added=" + added + " out=" + outFile);
    }
}
