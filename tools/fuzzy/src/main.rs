// Compile the original module inside a wrapper so private fold_char is tested too.
mod reference {
    include!(env!("CIB_FUZZY_RS"));
    pub fn table() {
        for c in char::MIN..=char::MAX {
            let folded = fold_char(c).collect::<String>();
            if !folded.starts_with(c) || folded.chars().count() != 1 {
                print!("{}", c as u32);
                for x in folded.chars() {
                    print!(" {}", x as u32);
                }
                println!();
            }
        }
    }
}
fn main() {
    if std::env::args().any(|a| a == "--table") {
        reference::table();
        return;
    }
    for line in std::io::stdin().lines().map_while(Result::ok) {
        let (a, b) = line.split_once('\t').unwrap();
        let result = reference::fuzzy_match(a, b);
        println!("{}\t{result:?}", reference::fold_for_match(a));
    }
}
