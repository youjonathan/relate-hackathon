// Stand-in python.exe for the install.ps1 test: install.ps1's Find-Python runs it and wants exit 0 and an existing path on stdout.
class FakePython {
    static int Main() {
        System.Console.WriteLine(System.Reflection.Assembly.GetExecutingAssembly().Location);
        return 0;
    }
}
