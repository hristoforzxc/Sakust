import java.nio.file.Path;
import java.util.Arrays;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.ArrayList;
import sakust.bindings.SakustHandles;

public final class HandleHost {
    static void check(boolean condition) {
        if (!condition) throw new AssertionError();
    }

    static void use(SakustHandles lib, int i) {
        byte[] data = {2, 0, (byte) i};
        try (var h = lib.try_create("#ключ 🐈" + i, data)) {
            data[1] = 7;
            check(lib.label(h).equals("ключ 🐈" + i));
            check(Arrays.equals(lib.fetch(h), new byte[]{0, (byte) i}));
            byte[] out = lib.replace_data(h, data, true);
            check(Arrays.equals(out, data));
            out[0] = -1;
            check(Arrays.equals(lib.fetch(h), data));
            lib.change(h, new byte[0]);
            check(lib.fetch(h).length == 0);
            try {
                lib.fail(h, "ошибка " + i);
                throw new AssertionError();
            } catch (SakustHandles.CallException e) {
                check(e.status == 3 && e.getMessage().equals("ошибка " + i));
            }
            check(!h.isClosed());
        }
    }

    public static void main(String[] args) throws Exception {
        var path = Path.of(args[0]);
        SakustHandles.Handle orphan;
        try (var first = new SakustHandles(path); var second = new SakustHandles(path)) {
            orphan = first.create(".kept", new byte[]{0});
            try {
                second.fetch(orphan);
                throw new AssertionError();
            } catch (IllegalArgumentException e) { check(e.getMessage().contains("another library")); }
            var safe = first.create(".safe", new byte[]{0});
            safe.close();
            safe.close();
            check(safe.isClosed());
            try {
                first.label(safe);
                throw new AssertionError();
            } catch (IllegalStateException e) { check(e.getMessage().contains("closed")); }
            var bad = first.create(".bad", new byte[]{0});
            try {
                first.crash(bad);
                throw new AssertionError();
            } catch (SakustHandles.CallException e) { check(e.status == 2 && e.getMessage().contains("cache trap")); }
            check(bad.isClosed() && first.label(orphan).equals("kept"));
            try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
                var tasks = new ArrayList<Future<?>>();
                for (int i = 0; i < 256; ++i) {
                    int k = i;
                    tasks.add(pool.submit(() -> use(first, k)));
                }
                for (var future : tasks) future.get();
            }
            check(first.ping(41) == 42);
        }
        check(orphan.isClosed());
        orphan.close();
    }
}
